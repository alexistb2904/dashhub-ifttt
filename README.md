# IFTTT for DashHub

Run IFTTT applets from a DashHub screen, and let your applets send messages, values and device states back. Anything IFTTT can reach becomes something you can control from DashHub: smart plugs and lights from brands without their own DashHub extension, Google Assistant and Alexa routines, phone notifications, sheets, calendars, emails.

![IFTTT widgets on a DashHub screen: applets, devices, home modes, a message box, values and the inbox](screenshots/overview.png)

![The controls of a lamp driven by IFTTT applets](screenshots/controls.png)

## Widgets

| Widget            | What it does                                                                                                                                                                                                                                                                                         |
| ----------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| IFTTT device      | A light, plug, fan, blind, garage door, lock, thermostat, TV, speaker or robot vacuum driven by your applets. A tap switches it, a long press opens its controls: on and off, level, colors, open, stop and close, temperature, volume and channels, modes. The controls list the applets to create. |
| Applet board      | A grid of applets. A tap runs one and shows when it last ran. A long press lets you type the three values first.                                                                                                                                                                                     |
| Home modes        | Home, Away, Night or your own. Each mode runs its applet.                                                                                                                                                                                                                                            |
| Message           | Type a text, or tap a quick message, to send it to an applet as Value1.                                                                                                                                                                                                                              |
| Values from IFTTT | Values your applets send: weather, a location, a stock price, anything.                                                                                                                                                                                                                              |
| IFTTT inbox       | The messages your applets send.                                                                                                                                                                                                                                                                      |

Actions work in buttons and automations too: run an applet with three values, send a JSON body, control a device, change the home mode. In every value, `{path}` is replaced by a live value from DashHub, such as `{weather.temp}`.

## Sending to IFTTT

1. At [ifttt.com/maker_webhooks](https://ifttt.com/maker_webhooks), open **Documentation** and copy your key into the extension's settings.
2. Create an applet whose trigger is **Webhooks → Receive a web request**, with the event name you use in DashHub. Its action can use Value1, Value2 and Value3.

An IFTTT device with the event prefix `living_lamp` sends one event per command: `living_lamp_on`, `living_lamp_off`, `living_lamp_level` (Value1: 0 to 100), `living_lamp_color` (Value1: `#rrggbb`, Value2: `rrggbb`), `living_lamp_temp`, `living_lamp_mode`, `living_lamp_open`… Create one applet for each command you want. Home modes send `home_mode_<mode>` with the mode's name in Value1.

## Receiving from IFTTT

Turn on **Receive from IFTTT**. The extension shows a private address on a relay ([ntfy.sh](https://ntfy.sh) by default, or your own ntfy server). DashHub keeps a connection open to it, so nothing has to reach your PC from the internet.

In an applet, use the action **Webhooks → Make a web request**: that address, method `POST`, content type `application/json`, and a body like this one (every key is optional):

```json
{
	"event": "doorbell",
	"title": "Someone is at the door",
	"message": "Front door camera",
	"set": { "outdoor_temp": "{{TempCelsius}}" },
	"device": "living_lamp",
	"on": true,
	"level": 70,
	"mode": "Away",
	"quiet": false
}
```

- `title` and `message` show a banner and go to the inbox. `quiet: true` skips the banner.
- `event` sets `ifttt.fresh.<event>` to true for five seconds. An automation with a **when** trigger on it runs each time the event comes in. `ifttt.events.<event>` keeps the count and the time.
- `set` stores values under `ifttt.vars`, for the Values widget and every core widget.
- `device` with `on`, `level`, `temp`, `current`, `color`, `mode`, `open`, `locked`… updates the state an IFTTT device shows.
- `mode` updates the Home modes widget.

A plain text body works too: it shows as a banner.

The address is the only key to your inbox, so keep it private. Messages stay on the relay for up to 12 hours, so DashHub catches up on what came in while it was off.

## Development

`python test_ifttt.py` runs the tests against a fake IFTTT and a fake relay. It expects the DashHub source next to this folder, or its path in `DASHHUB_SRC`.
