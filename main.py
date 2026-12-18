import asyncio
from tools import LoggerManager, print_handler, Pipeline, Remapper, Limiter, Power, Inverter, StateMachine
from hw import (
    Value, AnalogSensor, Button, NPX,
    Pattern, Static, ColorFade, Rainbow, SoundBar, SoundBarMirror, SoundSlider, RunningLight,
)

COLORS = [
    (1.0, 0.0, 0.0), (1.0, 0.5, 0.0), (1.0, 1.0, 0.0), (0.0, 1.0, 0.0), (0.0, 1.0, 0.5),
    (0.0, 1.0, 1.0), (0.0, 0.5, 1.0), (0.0, 0.0, 1.0), (0.5, 0.0, 1.0), (1.0, 0.0, 1.0),
    (1.0, 0.0, 0.5), (1.0, 1.0, 1.0), (0.5, 0.5, 0.5), (0.25, 0.25, 0.25), (0.0, 0.0, 0.0),
]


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

    poti_speed = Pipeline(poti, name='PotiSpeed').add(Remapper(0.0, 1.0, 1.0, 50.0))
    poti_inverted = Pipeline(poti, name='PotiInverted').add(Inverter(1.0, 1.0))
    mic_sound = (
        Pipeline(mic, name='MicSound')
        .add(Remapper(0.2, 0.9, 0.0, 1.0))
        .add(Limiter(0.0, 1.0))
        .add(Remapper(0.0, 1.0, poti_inverted.value, 1.0))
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
    def per_zone(make):
        return [make() for _ in range(4)]

    modes = [
        ('black', per_zone(Pattern)),
        ('static', per_zone(lambda: Static(color=c1, brightness=brightness.value))),
        ('fade', per_zone(lambda: ColorFade(color1=c1, color2=c2, brightness=brightness.value))),
        ('rainbow', per_zone(lambda: Rainbow(brightness=brightness.value, speed=5.0))),
        ('soundbar', per_zone(lambda: SoundBar(
            level=mic_sound.value, color1=c1, color2=c2, brightness=brightness.value, inverted=True))),
        ('soundbar_mirror', per_zone(lambda: SoundBarMirror(
            level=mic_sound.value, color1=c1, color2=c2, brightness=brightness.value, inverted=True))),
        ('soundslider', per_zone(lambda: SoundSlider(
            level=mic_sound.value, color1=c1, color2=c2, brightness=brightness.value,
            inverted=True, slider_size=3))),
    ]
    # running_light differs per zone (dot_size / num_dots)
    running = [
        RunningLight(color=c1, background_color=c2, dot_size=ds, num_dots=nd,
                     brightness=brightness.value, speed=poti_speed.value)
        for ds, nd in ((2, 2), (3, 4), (2, 2), (3, 4))
    ]
    modes.append(('running_light', running))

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

    strip1.async_start()
    strip2.async_start()

    return buttons, strip1, strip2, mode


async def main():
    refs = setup()  # keep references alive
    while True:
        await asyncio.sleep(1)


if __name__ == '__main__':
    asyncio.run(main())
