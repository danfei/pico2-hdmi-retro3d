import gc
import time

# 1.5s grace period so USB Ctrl-C can easily interrupt before HDMI starts
time.sleep_ms(1500)

import demo3d

while True:
    try:
        demo3d.run_demo()
        break
    except KeyboardInterrupt:
        break
    except Exception as e:
        print("DEMO ERR:", e)
        gc.collect()
        time.sleep_ms(1000)
