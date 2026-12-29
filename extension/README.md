# See it on me - the Chrome extension

See clothes from any shop page on a photo of yourself, made by your own Wardrowbe. Needs try-on
pictures to be set up ([ComfyUI](../docs/comfyui.md)) and a photo of you in the app.

## Install

1. Open `chrome://extensions` and turn on **Developer mode**.
2. Press **Load unpacked** and choose this `extension` folder. Keep the folder, as Chrome runs the
   extension from it. After an update, press the reload arrow on its card.
3. Pin the extension, click its icon and enter the address of your Wardrowbe. Be signed in to it in
   the same browser.

Works in Chrome 116 and newer and in other browsers built on it that have a side panel.

## Use

1. On a shop's page click the icon, or right-click a photo and choose **See it on me**.
2. Pick the photo. Chrome asks once per shop whether the extension may read its photos.
3. Check the type and color, then press **See it on me**. **What do I own that goes with it?** finds
   outfits with your own clothes, which you can see on you too.

The panel can be closed meanwhile. The pictures are also in the app, in Inspo under "Should I buy
it?", and are deleted after a week.

## What it can access

- The page you click the icon on, and no other. It looks there for large photos.
- The addresses you allow: your Wardrowbe and the shops' photo servers.
- Your Wardrowbe session, asked for when it is needed and kept in memory only. It stores nothing but
  the address.

There is no build step. The files are what runs.
