# Putting boB on a desk box

This is done in a web browser, with nothing to install. You need the box ([what to buy and print](../README.md#make-your-own-bob)), a USB cable that carries data (some only charge), and
**Chrome or Edge on a computer**: Firefox, Safari and phones won't do.

## 1. Pick the right file

Download one file from the [latest release](https://github.com/theAltaran/bob-server/releases/latest), under Assets. The model number, FNK0104 and a letter, is Freenove's name for the board.

| Your board | New box, or starting over | Already runs boB |
|---|---|---|
| **2.8"** black: FNK0104B, or FNK0104A without touch | `...black_2-8in-full-0x0.bin` | `...black_2-8in-update-0xe000.bin` |
| **3.5"** black: FNK0104N | `...black_3-5in-full-0x0.bin` | `...black_3-5in-update-0xe000.bin` |
| **Flash Address** | **`0x0`** | **`0xe000`** |
| **Its Wi-Fi and key** | erased | kept |

The address is also at the end of the file's name. The two always go together.

A box on 0.7 or newer doesn't normally need this to update: update the server, then send it the new version in boB's Settings > Devices.

## 2. Load it

1. Plug the box into the computer.
2. Open **<https://espressif.github.io/esptool-js/>** and look under **Program**, not Console.
3. Leave Baudrate at 921600 and click **Connect**. Choose the box in the list, often called "USB JTAG/serial debug unit" or "USB Serial", and click Connect there too.
   Wait for the black area to say it found an ESP32-S3.
4. In **Flash Address**, delete what's there and type the address for your file: `0x0` or `0xe000`.
5. Under **File**, choose the file you downloaded. Leave the other settings as they are. Don't click Erase Flash or tick "Erase all": they wipe the box's settings too.
6. Click **Program** and wait until it gets to 100% and says it's finished. Don't unplug it before that.
7. Click **Disconnect**, then unplug the box and plug it back in.

## 3. Connect it to boB

Only for a new box, or after the `full` file:

1. In boB, open Settings > Devices > **Add a device**, give the box a name and click **Make a key**. Tick Home Assistant if the box may control it. Copy the key now: it's only shown once.
2. The box shows a Wi-Fi name, **boB-setup**, and a password. Join that Wi-Fi with a phone or computer, and open <http://192.168.4.1> if the page doesn't open by itself.
3. Fill in your Wi-Fi's name and password (2.4 GHz: the box can't use 5 GHz), boB's address, and the key. Click **Save**.

The box restarts, shows its version and connects. Say "Hey Bob"!

## If it doesn't work

- **The box isn't in the list, or it won't connect.** Try another cable first. Otherwise unplug it, hold its **BOOT** button while plugging it back in, let go, and click Connect again.
- **"Failed to open serial port".** Something else is using it: close other tabs or programs such as Arduino, and try again.
- **It fails partway.** Click Disconnect, choose a lower Baudrate such as 115200, and start again from step 3.
- **The screen stays dark.** Most likely it was the other board's file, or the wrong address. It does no harm: load the right file.
- **It keeps restarting, or still has the old version.** Load the `full` file at `0x0`, and connect it to boB again.
- **To change its Wi-Fi, address or key later,** hold BOOT for three seconds while it's on.
