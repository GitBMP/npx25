import asyncio
import json
import os
from tools import Logger, LoggerManager, print_handler, Pipeline, Remapper, Limiter, Power, Inverter, Deadzone, StateMachine
from hw import (
    Value, AnalogSensor, Button, NPX,
    Pattern, Static, ColorFade, Rainbow, SoundBar, SoundBarMirror, SoundBarZones, SoundSlider, RunningLight, Sparkle, Flash, warm_white, random_hue,
)

COLORS = [
    (1.0, 0.0, 0.0), (1.0, 0.5, 0.0), (1.0, 1.0, 0.0), (0.0, 1.0, 0.0), (0.0, 1.0, 0.5),
    (0.0, 1.0, 1.0), (0.0, 0.5, 1.0), (0.0, 0.0, 1.0), (0.5, 0.0, 1.0), (1.0, 0.0, 1.0),
    (1.0, 0.0, 0.5), (1.0, 1.0, 1.0), (1.0, 0.625, 0.3125), (1.0, 0.4375, 0.125), (0.0, 0.0, 0.0),
]

STATE_FILE = 'state.json'
logger = Logger('Main')


def load_state():
    try:
        with open(STATE_FILE) as f:
            return json.load(f)
    except (OSError, ValueError):
        logger.info('No saved state, using defaults')
        return {}


def save_state(state):
    try:
        # write to a temp file first, so a power cut keeps the old state
        with open(STATE_FILE + '.tmp', 'w') as f:
            json.dump(state, f)
        os.rename(STATE_FILE + '.tmp', STATE_FILE)
    except OSError as e:
        logger.error(f'Saving state failed: {e}')


def setup():
    LoggerManager().add_handler(print_handler)

    # Values
    brightness_value = Value(0.1, type=float, min=0.0, max=1.0, step=0.1)
    brightness = Pipeline(brightness_value, name='Brightness').add(Power(2.0))
    color1 = Value(COLORS[0], choices=COLORS)
    color2 = Value(COLORS[3], choices=COLORS)

    def c1():
        return color1.value

    def c2():
        return color2.value

    # Sensors
    poti = AnalogSensor(pin=3, name='Poti')
    bright = AnalogSensor(pin=4, name='Bright', inverted=True)
    mic = AnalogSensor(pin=1, name='Mic')

    # laps per second: left = backwards, middle = still, right = forward
    poti_speed = (
        Pipeline(poti, name='PotiSpeed')
        .add(Remapper(0.0, 1.0, -1.0, 1.0))
        .add(Deadzone(0.1))
    )
    poti_inverted = Pipeline(poti, name='PotiInverted').add(Inverter(1.0, 1.0))
    mic_sound = (
        Pipeline(mic, name='MicSound')
        .add(Remapper(0.2, 0.9, 0.0, 1.0))
        .add(Limiter(0.0, 1.0))
        .add(Remapper(0.0, 1.0, lambda: poti_inverted.value() * 1.5 - 0.5, 1.0))  # floor -50%..100%
        .add(Limiter(0.0, 1.0))
    )

    # LED strips: 8 LED zone + rest
    strip1 = NPX(pin=9, num_leds=117, bpp=3, name='Strip1')
    strip1.add_zone(size=8, inverted=True)
    strip1.add_zone(size=-1)
    strip2 = NPX(pin=2, num_leds=117, bpp=3, name='Strip2')
    strip2.add_zone(size=8, inverted=False)
    strip2.add_zone(size=-1)

    # Patterns: one instance per zone (strip1 z0, strip1 z1, strip2 z0, strip2 z1)
    def half():
        return brightness.value() * 0.5

    zone_brightness = (half, brightness.value, half, brightness.value)

    def per_zone(make):
        return [make(b) for b in zone_brightness]

    modes = [
        ('black', per_zone(lambda b: Pattern())),
        ('static', per_zone(lambda b: Static(color=c1, brightness=b))),
        ('fade', per_zone(lambda b: ColorFade(color1=c1, color2=c2, brightness=b))),
        ('rainbow', per_zone(lambda b: Rainbow(brightness=b, speed=poti_speed.value))),
        ('soundbar_zones', per_zone(lambda b: SoundBarZones(level=mic_sound.value, brightness=b))),
        ('soundbar', per_zone(lambda b: SoundBar(
            level=mic_sound.value, color1=c1, color2=c2, brightness=b, inverted=True))),
        ('soundbar_mirror', per_zone(lambda b: SoundBarMirror(
            level=mic_sound.value, color1=c1, color2=c2, brightness=b, inverted=True))),
        ('soundslider', per_zone(lambda b: SoundSlider(
            level=mic_sound.value, color1=c1, color2=c2, brightness=b,
            inverted=True, slider_size=3))),
    ]
    # running_light differs per zone (dot_size / num_dots)
    def quarter_speed():
        return poti_speed.value() * 0.25

    zone_speed = (poti_speed.value, quarter_speed, poti_speed.value, quarter_speed)
    running = [
        RunningLight(color=c1, background_color=c2, dot_size=ds, num_dots=nd,
                     brightness=b, speed=sp)
        for ds, nd, b, sp in zip((2, 3, 2, 3), (2, 4, 2, 4), zone_brightness, zone_speed)
    ]
    modes.append(('running_light', running))
    # poti: calm -> lively
    for name, color in (('snow', warm_white), ('confetti', random_hue)):
        modes.append((name, per_zone(lambda b: Sparkle(level=poti_inverted.value, color=color, brightness=b))))
    modes.append(('flash', per_zone(lambda b: Flash(level=poti_inverted.value, brightness=b))))

    def enter(patterns):
        def fn():
            strip1.set_pattern(patterns[0], zone=0)
            strip1.set_pattern(patterns[1], zone=1)
            strip2.set_pattern(patterns[2], zone=0)
            strip2.set_pattern(patterns[3], zone=1)
        return fn

    mode = StateMachine(name='Mode')
    for name, patterns in modes:
        mode.add_state(name, on_enter=enter(patterns))

    # Buttons
    buttons = []
    for pin, fn in (
        (6, color2.inc), (8, color1.inc), (10, brightness_value.inc), (0, mode.next),
        (5, color2.dec), (7, color1.dec), (20, brightness_value.dec), (21, mode.prev),
    ):
        btn = Button(pin=pin, name=f'Btn{pin}')
        btn.set_callback(fn)
        btn.async_start()
        buttons.append(btn)

    # Restore saved state
    def get_state():
        return {'brightness': brightness_value.value, 'mode': mode.state(),
                'color1': color1.value, 'color2': color2.value}

    saved = load_state()
    try:
        brightness_value.value = max(0.0, min(float(saved['brightness']), 1.0))
        for color, key in ((color1, 'color1'), (color2, 'color2')):
            rgb = tuple(saved[key])  # JSON turns tuples into lists
            if rgb in COLORS:
                color.value = rgb
        mode.transition(saved['mode'])
    except (KeyError, TypeError, ValueError):
        if saved:
            logger.warning('Saved state is incomplete or invalid')

    strip1.async_start()
    strip2.async_start()

    return get_state, (buttons, strip1, strip2, mode)


async def main():
    get_state, refs = setup()  # keep references alive
    saved = previous = get_state()
    while True:
        await asyncio.sleep(1)
        state = get_state()
        # save once the values stopped changing, to spare the flash
        if state == previous and state != saved:
            save_state(state)
            saved = state
        previous = state


if __name__ == '__main__':
    asyncio.run(main())
