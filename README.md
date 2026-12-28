# Simple Door Control for Home Assistant

Controls and monitors doors connected to Arduino or ESP32 controllers running the HomeautoController library. It talks
to the controller directly over your local network.

Each door you add gets two entities:

- **Lock**: locks and unlocks the door using one of the controller's output pins.
- **Door sensor**: shows whether the door is open or closed, from one of the controller's input pins.

## Installation

Requires Home Assistant 2024.11 or later.

**HACS:** add `https://github.com/mrhteriyaki/door_control-ha` as a custom repository of type Integration, then
download **MRH Door Control**.

**Manual:** copy `custom_components/mrh_door_control` into the `custom_components` folder of your Home Assistant
configuration.

Restart Home Assistant after either method.

## Adding a door

Go to **Settings > Devices & services > Add integration**, search for **Door Control** and fill in:

| Field | Description |
|---|---|
| Device URL | Address of the controller, including `http://`, for example `http://192.168.1.50` |
| Name | Name used for the door's entities |
| Door sensor input pin | Pin number the door sensor is connected to |
| Lock output pin | Pin number that controls the lock |
| Stateless lock | See below |

To find the pin numbers, open the controller's URL in a browser. Inputs are listed as `DIN<pin>` and outputs as
`D<pin>`, so `DIN44` is input pin 44 and `D53` is output pin 53.

If one controller runs several doors, add the integration once per door using the same URL.

### Lock types

- **Normal** (stateless lock off): the output pin is held at 0 for locked and 1 for unlocked. The lock entity shows the
  current state.
- **Stateless** (stateless lock on): for doors that open with a short pulse, such as a garage door remote. Use the
  lock's **Open** action, which turns the output on for half a second. The lock state shows as unknown, so use the door
  sensor to see whether the door is open.

### Changing a controller's address

If a controller's IP address changes, choose **Reconfigure** from the door's menu on the integration page and enter the
new URL. Entities and their history are kept. Repeat this for each door on that controller.

## Change notifications

Controllers running HomeautoController firmware with notification support send a UDP packet to Home Assistant when a
pin changes, and Home Assistant polls them straight away. They are otherwise polled every 30 seconds.

This needs no setup, but UDP port 28555 must be reachable on Home Assistant from the controllers (check firewall rules
between VLANs, or publish the port if using Docker without host networking). If packets don't arrive, or the firmware
doesn't support notifications, the controller is polled every second.

## Security

Controllers accept commands over plain HTTP without a login, so anything that can reach one can unlock its door. Keep
them on a trusted or restricted network and don't expose them to the internet.
