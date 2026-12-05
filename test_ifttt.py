import asyncio
import importlib.util
import json
import os
import sys
import tempfile
from pathlib import Path

import aiohttp
from aiohttp import web

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(Path(os.environ.get("DASHHUB_SRC", HERE.parents[1] / "DashHub")) / "server"))
os.environ["DASHHUB_DATA"] = tempfile.mkdtemp()
spec = importlib.util.spec_from_file_location("ifttt_plugin", HERE / "plugin.py")
ifttt = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ifttt)

KEY = "maker-key-xyz"


class Fake:
    def __init__(self):
        self.fired, self.queue, self.since = [], asyncio.Queue(), []

    async def maker(self, req):
        if req.match_info["key"] != KEY:
            return web.Response(status=401, text="bad key")
        self.fired.append((req.match_info["event"], "json" in req.path, await req.json()))
        return web.Response(text="Congratulations!")

    async def ntfy(self, req):
        self.since.append(req.query.get("since"))
        r = web.StreamResponse()
        await r.prepare(req)
        await r.write(b'{"id":"o1","event":"open"}\n')
        while True:
            line = await self.queue.get()
            await r.write(json.dumps(line).encode() + b"\n")


class Host:
    def __init__(self):
        self.state, self.data, self.http = {}, Path(tempfile.mkdtemp()), aiohttp.ClientSession()
        self.settings, self.plugins, self.notes = {"port": 47615}, {}, []

    def set_state(self, key, value):
        self.state[key] = value

    def kick(self, *_):
        pass

    def notify(self, app, title, body="", *rest, **kw):
        self.notes.append((title, body))


async def until(check, seconds=5):
    for _ in range(int(seconds * 50)):
        if check():
            return
        await asyncio.sleep(0.02)
    raise AssertionError("timed out")


async def fails(call, words):
    try:
        await call
    except (ValueError, RuntimeError) as e:
        assert words in str(e).lower(), str(e)
        return
    raise AssertionError("did not fail")


async def main():
    fake = Fake()
    app = web.Application()
    app.router.add_post("/trigger/{event}/with/key/{key}", fake.maker)
    app.router.add_post("/trigger/{event}/json/with/key/{key}", fake.maker)
    app.router.add_get("/{topic}/json", fake.ntfy)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]
    ifttt.MAKER = f"http://127.0.0.1:{port}/trigger"
    ifttt.PULSE = 0.2

    host = Host()
    host.state["weather"] = {"temp": 18}
    plugin = ifttt.Ifttt(host, HERE)
    plugin.config = {"key": "", "inbox": False, "banners": True, "relay": f"http://127.0.0.1:{port}"}
    await plugin.start()
    assert "key" in plugin.status().lower() and host.state["ifttt"]["ready"] is False
    await fails(plugin.trigger("x"), "webhooks key")

    plugin.config["key"] = "nope"
    await fails(plugin.trigger("coffee"), "refused the webhooks key")
    plugin.config["key"] = KEY
    await plugin.trigger("coffee", value1="It is {weather.temp} C", value3="{missing.path}")
    await plugin.trigger_json("log", data='{"temp": {weather.temp}, "who": "me"}')
    await fails(plugin.trigger_json("log", data="{oops"), "valid json")
    await fails(plugin.trigger("bad name!"), "event name")

    await plugin.device("lamp", "toggle")
    await plugin.device("lamp", "level", "40")
    await plugin.device("lamp", "color", "FF8A3D")
    await plugin.device("lamp", "toggle")
    await plugin.device("heater", "temp", "{weather.temp}")
    await plugin.device("door", "unlock")
    await plugin.set_mode(mode="Away")
    await fails(plugin.device("lamp", "level", "abc"), "level")
    await fails(plugin.device("lamp", "color", "red"), "color")
    assert fake.fired == [
        ("coffee", False, {"value1": "It is 18 C", "value3": "{missing.path}"}),
        ("log", True, {"temp": 18, "who": "me"}),
        ("lamp_on", False, {}), ("lamp_level", False, {"value1": "40"}),
        ("lamp_color", False, {"value1": "#ff8a3d", "value2": "ff8a3d"}), ("lamp_off", False, {}),
        ("heater_temp", False, {"value1": "18"}), ("door_unlock", False, {}),
        ("home_mode_away", False, {"value1": "Away"}),
    ], fake.fired
    devices = host.state["ifttt_devices"]
    assert devices["lamp"]["on"] is False and devices["lamp"]["level"] == 40 and devices["lamp"]["color"] == "#ff8a3d"
    assert devices["heater"]["temp"] == 18 and devices["door"]["locked"] is False and host.state["ifttt"]["mode"] == "Away"
    assert [e["ok"] for e in host.state["ifttt_log"]][-1] is True and KEY not in json.dumps(host.state)

    plugin.config["inbox"] = True
    await plugin.configure()
    await until(lambda: plugin.listening)
    assert plugin.topic.startswith("dashhub-") and plugin.topic in plugin.status() and fake.since == ["10m"]
    fake.queue.put_nowait({"id": "m1", "event": "message", "message": json.dumps({
        "event": "Doorbell", "title": "Ding dong", "message": "Front door", "set": {"Outdoor temp": 4.5, "rain": True},
        "device": "lamp", "on": True, "level": 70})})
    await until(lambda: host.state["ifttt"]["events"].get("doorbell"))
    s = host.state["ifttt"]
    assert s["fresh"]["doorbell"] is True and s["last"]["event"] == "doorbell" and s["vars"] == {"outdoor_temp": 4.5, "rain": True}
    assert host.state["ifttt_devices"]["lamp"]["on"] is True and host.state["ifttt_devices"]["lamp"]["level"] == 70
    assert host.notes[-1] == ("Ding dong", "Front door") and host.state["ifttt_feed"][-1]["title"] == "Ding dong"
    await until(lambda: host.state["ifttt"]["fresh"]["doorbell"] is False)

    fake.queue.put_nowait({"id": "m2", "event": "message", "message": "Washing machine done"})
    fake.queue.put_nowait({"id": "m3", "event": "message", "message": json.dumps({"mode": "Night", "quiet": True, "title": "Night"})})
    await until(lambda: host.state["ifttt"]["mode"] == "Night")
    assert host.notes[-1] == ("Washing machine done", "") and plugin.since == "m3"
    assert await plugin.storage.get("since") == "m3" and (await plugin.storage.get("vars"))["rain"] is True

    await plugin.stop()
    plugin = ifttt.Ifttt(host, HERE)
    plugin.config = {"key": KEY, "inbox": True, "relay": f"http://127.0.0.1:{port}"}
    await plugin.start()
    await until(lambda: plugin.listening)
    assert fake.since[-1] == "m3" and host.state["ifttt"]["vars"]["outdoor_temp"] == 4.5
    await plugin.stop()
    await host.http.close()
    await runner.shutdown()


asyncio.run(main())
print("ifttt: ok")
