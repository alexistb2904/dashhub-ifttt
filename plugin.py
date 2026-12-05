import asyncio
import json
import re
import secrets
import time

import aiohttp

from dashhub.api import Plugin, action, field, preset

MAKER = "https://maker.ifttt.com/trigger"
EVENT = re.compile(r"[A-Za-z0-9_-]{1,80}")
PLACE = re.compile(r"\{([A-Za-z0-9_.-]+)\}")
KINDS = ["light", "plug", "fan", "shade", "garage", "lock", "thermostat", "tv", "speaker", "vacuum"]
COMMANDS = {
    "on": "ifttt.c_on", "off": "ifttt.c_off", "toggle": "ifttt.c_toggle", "level": "ifttt.c_level", "color": "ifttt.c_color",
    "open": "ifttt.c_open", "close": "ifttt.c_close", "stop": "ifttt.c_stop", "lock": "ifttt.c_lock", "unlock": "ifttt.c_unlock",
    "temp": "ifttt.c_temp", "mode": "ifttt.c_mode", "volume_up": "ifttt.c_volume_up", "volume_down": "ifttt.c_volume_down",
    "mute": "ifttt.c_mute", "channel_up": "ifttt.c_channel_up", "channel_down": "ifttt.c_channel_down", "play": "ifttt.c_play",
    "pause": "ifttt.c_pause", "start": "ifttt.c_start", "dock": "ifttt.c_dock",
}
REMEMBER = {"on": ("on", True), "off": ("on", False), "open": ("open", True), "close": ("open", False), "lock": ("locked", True),
            "unlock": ("locked", False), "play": ("playing", True), "pause": ("playing", False), "start": ("running", True),
            "dock": ("running", False)}
PULSE = 5
LOG = 30


def slug(text):
    return re.sub(r"[^a-z0-9]+", "_", str(text).strip().lower()).strip("_")


def resolve(state, path):
    value = state
    for part in path.split("."):
        if isinstance(value, dict):
            value = value.get(part)
        elif isinstance(value, list) and part.isdigit() and int(part) < len(value):
            value = value[int(part)]
        else:
            return None
    return value


def fill(text, state):
    def one(m):
        value = resolve(state, m.group(1))
        return m.group(0) if value is None else str(value)
    return PLACE.sub(one, str(text if text is not None else ""))


def clean(value, size=300):
    if isinstance(value, (bool, int, float)) or value is None:
        return value
    return str(value)[:size]


class Ifttt(Plugin):
    id = "ifttt"
    name = "ifttt.name"
    description = "ifttt.description"
    icon = "bolt"
    private_storage = True
    settings = [
        field("key", "ifttt.key", kind="secret", help="ifttt.key_help"),
        field("inbox", "ifttt.receive", kind="bool", default=False, help="ifttt.receive_help"),
        field("banners", "ifttt.banners", kind="bool", default=True, help="ifttt.banners_help"),
        field("relay", "ifttt.relay", default="https://ntfy.sh", help="ifttt.relay_help", advanced=True),
    ]
    widgets = [
        dict(type="ifttt.device", label="ifttt.device", icon="lightbulb", w=2, h=2, fields=[
            field("event", "ifttt.event_prefix", help="ifttt.event_prefix_help"),
            field("kind", "ifttt.kind", kind="select", default="light", choices=[[k, f"ifttt.k_{k}"] for k in KINDS]),
            field("name", "ifttt.name_shown"),
            field("icon", "ifttt.icon", kind="icon"),
            field("dim", "ifttt.has_level", kind="bool", default=False, help="ifttt.has_level_help"),
            field("color", "ifttt.has_color", kind="bool", default=False, help="ifttt.has_color_help"),
            field("modes", "ifttt.modes", kind="list", help="ifttt.device_modes_help"),
        ]),
        dict(type="ifttt.board", label="ifttt.board", icon="grid", w=4, h=4, fields=[
            field("events", "ifttt.applets", kind="list", help="ifttt.applets_help"),
            field("icon", "ifttt.icon", kind="icon", default="bolt"),
        ]),
        dict(type="ifttt.modes", label="ifttt.home_modes", icon="home", w=4, h=2, fields=[
            field("event", "ifttt.event_prefix", default="home_mode", help="ifttt.mode_prefix_help"),
            field("modes", "ifttt.modes", kind="list", default=["Home", "Away", "Night"]),
        ]),
        dict(type="ifttt.send", label="ifttt.message", icon="send", w=4, h=3, fields=[
            field("event", "ifttt.event", help="ifttt.message_event_help"),
            field("title", "ifttt.title_shown"),
            field("quick", "ifttt.quick_messages", kind="list", help="ifttt.quick_messages_help"),
        ]),
        dict(type="ifttt.values", label="ifttt.values", icon="chart", w=4, h=3, fields=[
            field("names", "ifttt.values_shown", kind="list", source="ifttt.names", help="ifttt.values_shown_help"),
        ]),
        dict(type="ifttt.inbox", label="ifttt.inbox", icon="bell", w=4, h=4, fields=[]),
    ]
    presets = [
        preset("ifttt.last_received", "bell", "value", text="{ifttt.last.event}", label="ifttt.last_received", icon="bell"),
    ]

    async def start(self):
        self.topic = await self.storage.get("topic")
        if not self.topic:
            self.topic = "dashhub-" + secrets.token_urlsafe(18).replace("_", "").replace("-", "")[:24]
            await self.storage.set("topic", self.topic)
        self.since = await self.storage.get("since")
        self.vars = await self.storage.get("vars", {})
        self.devices = await self.storage.get("devices", {})
        self.mode = await self.storage.get("mode", {})
        self.events, self.fresh, self.last = {}, {}, None
        self.log = []
        self.listening = False
        self.problem = None
        self.jobs = set()
        self.task = None
        self._publish()
        self._listen()

    async def stop(self):
        if self.task:
            self.task.cancel()
        for job in self.jobs:
            job.cancel()

    async def configure(self):
        self._listen()
        self._publish()

    def status(self):
        if not self.config.get("key"):
            return self.t("ifttt.paste_your_key")
        if self.problem:
            return self.problem
        if self.config.get("inbox"):
            return self.t("ifttt.inbox_address" if self.listening else "ifttt.inbox_connecting", url=self._inbox_url())
        return None

    def _inbox_url(self):
        return f"{str(self.config.get('relay') or 'https://ntfy.sh').rstrip('/')}/{self.topic}"

    # Sending

    async def _fire(self, event, body, json_body=False):
        key = str(self.config.get("key") or "").strip()
        if not key:
            raise ValueError(self.t("ifttt.paste_your_key"))
        event = str(event or "").strip()
        if not EVENT.fullmatch(event):
            raise ValueError(self.t("ifttt.bad_event_name"))
        url = f"{MAKER}/{event}/{'json/' if json_body else ''}with/key/{key}"
        entry = {"event": event, "at": time.time(), "ok": False}
        try:
            async with self.http.post(url, json=body) as r:
                status = r.status
        except (aiohttp.ClientError, asyncio.TimeoutError):
            self._logged(entry)
            raise RuntimeError(self.t("ifttt.isnt_answering")) from None
        if status in (401, 403):
            self._logged(entry)
            raise ValueError(self.t("ifttt.wrong_key"))
        if status >= 400:
            self._logged(entry)
            raise RuntimeError(self.t("ifttt.refused", code=status))
        entry["ok"] = True
        self._logged(entry)

    def _logged(self, entry):
        self.log = (self.log + [entry])[-LOG:]
        self.publish(self.log, part="log")

    def _values(self, *values):
        return {f"value{i}": fill(v, self.host.state) for i, v in enumerate(values, 1) if str(v or "") != ""}

    @action("trigger", "ifttt.trigger_an_applet", icon="bolt", short="ifttt.applet", fields=[
        field("event", "ifttt.event", help="ifttt.event_help"),
        field("value1", "ifttt.value1", help="ifttt.value_help"),
        field("value2", "ifttt.value2", advanced=True),
        field("value3", "ifttt.value3", advanced=True),
    ])
    async def trigger(self, event="", value1="", value2="", value3=""):
        await self._fire(event, self._values(value1, value2, value3))

    @action("trigger_json", "ifttt.send_json", icon="send", fields=[
        field("event", "ifttt.event", help="ifttt.json_event_help"),
        field("data", "ifttt.json_data", kind="textarea", help="ifttt.json_data_help"),
    ])
    async def trigger_json(self, event="", data=""):
        try:
            body = json.loads(fill(data, self.host.state)) if str(data or "").strip() else {}
        except ValueError:
            body = None
        if not isinstance(body, (dict, list)):
            raise ValueError(self.t("ifttt.json_isnt_valid"))
        await self._fire(event, body, json_body=True)

    @action("device", "ifttt.control_a_device", icon="lightbulb", active="ifttt_devices.{event}.on", fields=[
        field("event", "ifttt.event_prefix", help="ifttt.event_prefix_help"),
        field("command", "ifttt.command", kind="select", default="toggle", choices=[[k, v] for k, v in COMMANDS.items()]),
        field("value", "ifttt.value", help="ifttt.device_value_help"),
    ])
    async def device(self, event="", command="toggle", value=""):
        base = str(event or "").strip()
        if not EVENT.fullmatch(base):
            raise ValueError(self.t("ifttt.bad_event_name"))
        if command not in COMMANDS:
            raise ValueError(self.t("ifttt.pick_a_command"))
        known = self.devices.get(base, {})
        if command == "toggle":
            command = "off" if known.get("on") else "on"
        value = fill(value, self.host.state)
        extra = ""
        if command == "level":
            value = str(max(0, min(100, round(float(value or 0)))) if re.fullmatch(r"-?\d+(\.\d+)?", str(value)) else "")
            if not value:
                raise ValueError(self.t("ifttt.write_a_level"))
        elif command == "color":
            if not re.fullmatch(r"#?[0-9a-fA-F]{6}", str(value)):
                raise ValueError(self.t("ifttt.pick_a_color"))
            value = "#" + str(value).lstrip("#").lower()
            extra = value.lstrip("#")
        elif command == "temp":
            if not re.fullmatch(r"-?\d+(\.\d+)?", str(value)):
                raise ValueError(self.t("ifttt.write_a_temperature"))
        await self._fire(f"{base}_{command}", self._values(value, extra))
        self._remember(base, command, value)

    def _remember(self, base, command, value):
        d = dict(self.devices.get(base, {}))
        if command in REMEMBER:
            key, on = REMEMBER[command]
            d[key] = on
        elif command == "level":
            d["level"] = int(value)
            d["on"] = int(value) > 0
        elif command == "color":
            d.update(color=value, on=True)
        elif command == "temp":
            d["temp"] = float(value)
        elif command == "mode":
            d["mode"] = value
        elif command == "mute":
            d["muted"] = not d.get("muted")
        d["at"] = time.time()
        self.devices[base] = d
        self._save("devices", self.devices)
        self._publish()

    @action("mode", "ifttt.change_the_home_mode", icon="home", fields=[
        field("event", "ifttt.event_prefix", default="home_mode", help="ifttt.mode_prefix_help"),
        field("mode", "ifttt.mode", help="ifttt.mode_help"),
    ])
    async def set_mode(self, event="home_mode", mode=""):
        base, mode = str(event or "home_mode").strip(), str(mode or "").strip()
        if not mode or not slug(mode):
            raise ValueError(self.t("ifttt.write_a_mode"))
        await self._fire(f"{base}_{slug(mode)}", self._values(mode))
        self.mode[base] = mode
        self._save("mode", self.mode)
        self._publish()

    # Receiving

    def _listen(self):
        if self.task:
            self.task.cancel()
            self.task = None
        self.listening = False
        if self.config.get("inbox"):
            self.task = asyncio.create_task(self._keep())

    async def _keep(self):
        wait = 2
        while True:
            try:
                await self._stream()
                wait = 2
            except asyncio.CancelledError:
                raise
            except (aiohttp.ClientError, asyncio.TimeoutError, OSError, ValueError) as e:
                self.problem = self.t("ifttt.relay_unreachable", error=type(e).__name__) if wait > 8 else None
            self.listening = False
            await asyncio.sleep(wait)
            wait = min(wait * 2, 60)

    async def _stream(self):
        params = {"since": self.since or "10m"}
        timeout = aiohttp.ClientTimeout(total=None, connect=10, sock_read=90)
        async with aiohttp.ClientSession(timeout=timeout) as session, session.get(self._inbox_url() + "/json", params=params) as r:
            if r.status != 200:
                raise ValueError(f"HTTP {r.status}")
            self.listening, self.problem = True, None
            async for line in r.content:
                line = line.strip()
                if not line:
                    continue
                msg = json.loads(line)
                if msg.get("event") != "message":
                    continue
                self.since = str(msg.get("id") or self.since or "")
                self._save("since", self.since)
                self.receive(msg.get("message") or "", msg.get("title") or "")

    def receive(self, text, title=""):
        text = str(text or "").strip()[:4000]
        try:
            data = json.loads(text) if text.startswith("{") else None
        except ValueError:
            data = None
        if not isinstance(data, dict):
            data = {"title": title, "message": text} if title else {"message": text}
        now = time.time()
        event = slug(data.get("event") or "")
        if event:
            self.events[event] = {"count": self.events.get(event, {}).get("count", 0) + 1, "at": now, "value": clean(data.get("value"))}
            self.fresh[event] = True
            self.last = {"event": event, "at": now}
            self._spawn(self._unpulse(event, now))
        changed = set()
        if isinstance(data.get("set"), dict):
            for k, v in list(data["set"].items())[:40]:
                if slug(k):
                    self.vars[slug(k)] = clean(v)
            changed.add("vars")
        base = str(data.get("device") or "").strip()
        if EVENT.fullmatch(base):
            d = dict(self.devices.get(base, {}))
            for key in ("on", "open", "locked", "playing", "running", "muted"):
                if isinstance(data.get(key), bool):
                    d[key] = data[key]
            for key in ("level", "temp", "current"):
                if isinstance(data.get(key), (int, float)) and not isinstance(data.get(key), bool):
                    d[key] = data[key]
            for key in ("color", "mode", "state"):
                if data.get(key) is not None:
                    d[key] = clean(data[key], 60)
            d["at"] = now
            self.devices[base] = d
            changed.add("devices")
        elif data.get("mode") is not None:
            self.mode[slug(data.get("prefix") or "home_mode") or "home_mode"] = clean(data["mode"], 60)
            changed.add("mode")
        for part in changed:
            self._save(part, getattr(self, part))
        head = clean(data.get("title") or "", 120)
        body = clean(data.get("message") or "", 400)
        if head or body:
            self.record(data.get("icon") if isinstance(data.get("icon"), str) else "bell", head or body, body if head else "", banner=False)
            if self.config.get("banners", True) and not data.get("quiet"):
                self.notify(head or body, body if head else "")
        self._publish()

    async def _unpulse(self, event, at):
        await asyncio.sleep(PULSE)
        if self.events.get(event, {}).get("at") == at:
            self.fresh[event] = False
            self._publish()

    def _spawn(self, job):
        task = asyncio.create_task(job)
        self.jobs.add(task)
        task.add_done_callback(self.jobs.discard)

    def _save(self, key, value):
        self._spawn(self.storage.set(key, value))

    def _publish(self):
        self.publish({
            "ready": bool(self.config.get("key")), "inbox": bool(self.config.get("inbox")), "listening": self.listening,
            "mode": self.mode.get("home_mode"), "modes": self.mode, "vars": self.vars, "names": sorted(self.vars),
            "events": self.events, "fresh": self.fresh, "last": self.last,
        })
        self.publish(self.devices, part="devices")
