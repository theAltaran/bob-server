# Versions

The server and the desk box share one version number and are released together. Up to 0.6 they were only counted for the box,
as "revision 6" and so on; the numbers here are the same ones with 0. in front.

## 0.9.2.2 "Push It, Push It Real Good"
- Nothing new in what boB does. It was the first update sent to desk boxes without a tap, and that works.

## 0.9.2.1 "It's Alive (2.8")"
- The 2.8" box runs on a real board.
- Change a desk box's volume in Settings > Devices. It follows what you do on the box too.
- Full volume on a desk box is now what 70% was, as more was too loud. Boxes keep sounding as loud as they did, up to that.
- For emergencies, an admin can update desk boxes without anyone there to tap: tick "Emergency: update without asking" in Settings > Devices before sending. It counts for that one push, and waits until nobody needs the box. Boxes need this version first, so getting this one still takes a tap.
- The password and address on a box's setup screen are much bigger.

## 0.9.2 "Good Night, boB"
- Rename a device: Settings > Devices > Rename. It keeps its key, so there's nothing to change on the box.
- Put a desk box to sleep: the Sleep button next to it in Settings, or a little moon in the corner of its screen, which you switch on there under Screen. Everything is off then, also the microphone and Wi-Fi, so it can't hear you or ring. Tap its screen or press BOOT to wake it. Turning its power off and on does too.

## 0.9.0 "Without Others, It's No Fun"
- The same boB as 0.8.7 under a new number: everything from the 0.8 versions, ready to share with others.

## 0.8.7 "Beauty Sleep"
- A desk box dims its screen after 10 minutes without anyone needing boB, and turns it off after an hour. "Hey Bob", a tap, an alarm or news lights it up again. While it's off, the first tap only does that.
- Each box can do that differently, and be less bright: Settings > Devices, under Screen.
- Desk boxes show how long a timer has left, and stay on until it rings.
- A new stick figure show: a red go-kart, and boB watches it race by.
- Browsers can tell signing up from signing in, so they can offer to make up a password and save it.

## 0.8.6 "Heads Up"
- Once a mail server is set up, everyone needs a code from their email on browsers boB doesn't know yet, unless an admin switches that off under People. Whoever has no address yet is asked for one when they sign in.
- Whoever keeps guessing is blocked: after ten wrong passwords or codes from one address, it can't sign in for an hour, then longer each time. Admins see blocked addresses under People. Someone else's wrong guesses no longer keep you out.
- boB tells you when a movie or show you asked for is ready to watch, and also when a request was turned down. Desk boxes say it aloud, between 8 in the morning and 10 at night.
- "Hey Bob, good morning" gets you the weather, today's reminders and what's new in the library.
- The Android app rings reminders and shows that news as notifications when it isn't open, also without a connection. It looks for new ones every 15 minutes and whenever you leave the app.

## 0.8.5 "Are You Sure You Are You"
- Everyone can add their email address, on the Main tab of Settings. boB sends a code there to check it's theirs. Admins give new people one, once a mail server is set up.
- Signing in can take a code from your email, on browsers and phones boB doesn't know yet. Each person can turn that on, or an admin can for everyone. Desk boxes don't need one. There are backup codes for when no email comes.
- "Forgot password?" on the sign-in page: boB emails a code to pick a new one.
- An admin can show a Sign up button on the sign-in page, under People. It's off until then, and new people need a code from their email too.
- boB's emails look like him.

## 0.8.4 "I Seer You"
- An admin can say what everyone calls the library, in Settings > Connections. boB uses that name instead of Jellyfin, and understands it too: "is Heat on MovieBox?"

## 0.8.3
- Ask boB for a movie or show ("find me the movie Dune") and he looks it up in Seerr, asks which one you mean, by year or who's in it, and which seasons, and then requests it for Jellyfin. He also says when it's already there or on its way. An admin connects Seerr once, in Settings under Connections, with a Seerr user for boB; after that everyone can ask.
- An admin can set up a mail server under Connections too. It's for later: boB only sends a test email so far.
- People who aren't admins can pick what boB thinks with, on the Main tab: the server's own AI or OpenAI, once an admin has set up both. Until they pick, they get the admin's choice, also when that changes. They no longer see which model it is.
- How to put boB on a desk box with a web browser: `box/INSTALL.md`.

## 0.8.2
- boB can check the weather with Pirate Weather: right now, the coming hours, the week and official alerts. An admin adds the key in Settings, on the Main tab. Each person has their own zip code, and can switch it off.
- Settings shows stars where a key or token is saved, so it's clear there is one. The real one still never leaves the server.
- An Android app: boB's web page with its own icon.

## 0.8.1
- Settings has an AI tab, for admins: boB can think with Ollama or with OpenAI, and which model. It's one choice for everyone. The other one's settings are kept, to switch back.
- Once a day the server looks for new models, on Ollama and OpenAI. It only updates the list, never the model in use.
- Everyone can see on the Main tab which AI that is, and whether what they say goes to OpenAI.
- boB no longer cuts himself off when his own voice sounds like "stop" to his microphone.
- `OLLAMA_URL` and `OLLAMA_MODEL` in `.env` are only read the first time, and can be removed after that.

## 0.8 "Little Brother"
- Runs on Freenove's 2.8" black ESP32-S3 display too, with or without a touch screen: `freenove_esp32-s3_black_2-8in`. Without one, a
  short press of BOOT is the tap.
- An update goes nowhere until an admin sends it, in Settings under Devices: to one box to try it, then to all. Each box still asks first.
- Settings shows which kind each box is, beside its version and battery, and remembers it while the box is off.
- A box refuses a program made for another kind.

## 0.7.4
- Each version's files for the boxes have their own folder in `releases/`.

## 0.7.3
- Nothing new: made to try updating a box over Wi-Fi.

## 0.7.2
- The touch screen works. It noticed only the first touch after starting, and thought that finger never let go.
- A short press of BOOT answers the update question too, in case the touch screen doesn't work.
- The server's log says so if a box's touch screen isn't answering.

## 0.7.1
- After an update over Wi-Fi, the box says so when it's back.

## 0.7
- The server updates the boxes over Wi-Fi. A box that doesn't match asks on its screen, and nothing happens until someone taps Update.
  This works from 0.7 on, so 0.7 itself still has to be loaded by USB.
- If a new program doesn't start, or can't reach boB within 5 minutes, the box goes back to the one it had.
- The file for updating a box by USB is now loaded at `0xe000`, not `0x10000`. It still keeps the box's settings.

## 0.6
- One version for the server and the box. Settings, the server's log and the box show it, and boB says so when a box doesn't match.
- The box measures its battery every 30 seconds. Ask "how's your battery?" for a gauge, or look in Settings under Devices.

## 0.5
- The box says which kind it is, on the setup page and to the server. This one is `freenove_esp32-s3_black_3-5in`.

## 0.4
- A tap stops boB talking, or an alarm, while the box's microphone is off too.

## 0.3
- The box shows its revision.

## 0.2
- Holding the box's screen opens setup only while there's no connection to boB. Holding BOOT for 3 seconds always does.
- A failed touch reading counts as not touched.
- The box leaves setup by itself after 3 minutes if nobody joins and there are saved settings.
- It tells the server its revision and why it last started.
- `https://` can be left off a domain name in setup.

## 0.1
- First version of the box.
