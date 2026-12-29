# Try-on pictures with ComfyUI

wardrowbe can show an outfit on a photo of you. It sends your photo and one picture with all pieces of the outfit to your own [ComfyUI](https://github.com/comfyanonymous/ComfyUI) server and stores the result. The feature is off, and its card on the outfit page hidden, until you set it up here.

## 1. Make the workflow

Any image editing model that takes two reference pictures and a text works. Which one is right depends on your graphics card. Models that only make pictures from text, such as Z-Image Turbo, cannot dress a person in a photo.

### Ready-made: FLUX.2 klein 4B

wardrowbe comes with [flux2-klein.json](../backend/app/workflows/flux2-klein.json) and uses it unless you set up another one. It needs only nodes that come with ComfyUI. Update ComfyUI, download these files into its `models` folder and go to step 2:

| File | Folder | Size |
|------|--------|------|
| [flux-2-klein-4b-fp8.safetensors](https://huggingface.co/black-forest-labs/FLUX.2-klein-4b-fp8) | `diffusion_models` | 4.1 GB |
| [qwen_3_4b_fp4_flux2.safetensors](https://huggingface.co/Comfy-Org/flux2-klein-4B/tree/main/split_files/text_encoders) | `text_encoders` | 3.9 GB |
| [flux2-vae.safetensors](https://huggingface.co/Comfy-Org/flux2-dev/tree/main/split_files/vae) | `vae` | 0.3 GB |

On a laptop graphics card with 6 GB, the first picture took 21 seconds and the next 10, using about 5 GB. If yours runs out of memory, start ComfyUI with `--reserve-vram 1`, or lower both `megapixels` values in the file from 0.6 to 0.4.

### Your own workflow

1. Open an image editing workflow with two Load Image nodes in ComfyUI and run it once by hand with a photo of yourself and a picture of clothes, until you like the result.
2. Rename three nodes (right-click, Title). wardrowbe finds them by these names:

   | Title | Node | What wardrowbe puts in |
   |-------|------|------------------------|
   | `wardrowbe person` | Load Image | The photo of the user |
   | `wardrowbe garments` | Load Image | All pieces of the outfit on one white picture |
   | `wardrowbe prompt` | The text node (optional) | What to do, with the names of the pieces |

   The text goes into an input called `text` or `prompt`. Every `seed` or `noise_seed` gets a new random number per picture.
3. End the workflow in a Preview Image node instead of Save Image if ComfyUI should not keep a copy.
4. Export it with **Export (API)**. The normal save file does not work.

The prompt wardrowbe writes was tested with this model. Other models may need other words. What worked and what did not is in [local-ai-notes.md](local-ai-notes.md).

## 2. Connect it

ComfyUI has to accept connections from other machines, which it does when started with `--listen`. It has no login, so anyone who can reach the port can use it: keep it on a network you trust and never put it on the internet.

There are two places for its address:

- **In the app**, for your own account: Settings, Picture Server (ComfyUI). "Test Connection" also names the model files that are missing on that computer.
- **In the environment**, as the default for everybody without a server of their own:

```env
COMFYUI_URL=http://192.0.2.10:8188
# COMFYUI_WORKFLOW=/config/comfyui/try-on.json
# COMFYUI_TIMEOUT=300
# COMFYUI_SHARES_GPU=true
```

The address is enough for the ready-made workflow. `COMFYUI_WORKFLOW` replaces it with your own for all servers, and the backend and the worker both read that file. With Docker Compose, mount it in a `docker-compose.override.yml`:

```yaml
services:
  backend:
    volumes:
      - ./comfyui:/config/comfyui:ro
  worker:
    volumes:
      - ./comfyui:/config/comfyui:ro
```

On Kubernetes, put the file in a ConfigMap and mount it into the backend and the worker. Restart both after changing the file.

Set `COMFYUI_SHARES_GPU=true`, or the switch in the settings, when ComfyUI and Ollama use the same graphics card and do not both fit in its memory. wardrowbe then unloads the models it uses in Ollama before each picture and ComfyUI's models after it. The two also take turns: a picture waits for the answer Ollama is working on, and suggestions, tagging and style checks wait up to a minute for a picture and then ask the user to try again in a few minutes. This covers what wardrowbe starts itself, not pictures you make in ComfyUI or chats with Ollama. For an address set in the app, the AI server on the same host counts as sharing the card, or else the first one in your list. Turning the switch off takes up to a day to end the waiting on the AI side.

If the computer sleeps when idle, make sure it stays awake while ComfyUI works. A picture sends no requests to Ollama, so a script that only watches Ollama sees an idle computer.

A proxy that wakes the computer can sit in between. Requests wait up to 150 seconds for their answer, so it has two minutes to wake it. It has to pass on normal HTTP requests and uploads of a few megabytes; wardrowbe does not use ComfyUI's WebSocket.

Set `WAKE_URL` to an address that sends a Wake-on-LAN packet to that computer when it gets a POST. wardrowbe then calls it with every request to the AI and ComfyUI from the server's environment, and every 30 seconds until the work is done. So a computer that falls asleep in between is woken again. The settings also get a "Wake up" button. The packet does not reset the idle timer of the computer, so the script or power plan that sends it to sleep still has to respect ComfyUI's queue (`GET /queue`). wardrowbe cannot send the packet itself: from inside a container it does not reach the other machines.

When the computer does not answer, ironing waits and tries again every five minutes for two days. Other pictures fail and say why.

## Good to know

- Each picture can keep the pose of the photo or use another one: hand in pocket, hands on hips, walking, sitting or from behind. The clothes are photographed from the front, so the model makes up their back.
- "Improve my outfit" makes a second picture with a random idea: an accessory from the wardrobe, one or two to buy, another way to wear a piece, or another pose. The ideas follow simple rules in `backend/app/services/improve.py` (weather, occasion, shoe colour), not an AI. The outfit itself does not change, and ideas to buy can go on the wishlist.
- "New looks on you", on the dashboard and in Inspo, makes three pictures of the user in styles made of clothes they do not own, each piece with a wishlist button. Two are each in one of 28 styles, the third is a surprise: pieces of several styles mixed, in random colours. You can also say what you are looking for: an occasion, such as office or date, leaves only its styles, and a style picked by name comes three times in different colours, whatever the weather. New ones are added to those of the day. "New photos of me" on the Inspo board opens the same. The styles and their pieces are a fixed list in `backend/app/services/new_looks.py`; the weather, the user's colours and what they own decide, not an AI. The model gets the photo and a description of the clothes, no picture of them. For that wardrowbe takes the clothes picture out of a workflow that uses `ReferenceLatent` nodes, like the built-in one; any other workflow gets an empty white picture instead.
- "See it on me", in Inspo under "Should I buy it?", shows the user in a piece from a photo taken in a shop or saved from a website, alone or with an outfit of their own clothes. It takes two pictures: first the piece alone, then the user in it, because the shirt and trousers of a model on the photo came along otherwise. Shoes and accessories skip the first one, so photograph them without other clothes. The picture shows colour and style, not whether the size fits. The shop's photo and the picture are deleted after a week.
- Users add, replace and delete their photo under "My photo" in the settings. The card shows up once a ComfyUI is connected.
- "Iron this item", under the photo of a garment, makes three smooth versions of the photo to choose from, for example when it was taken creased on a hanger. It needs no photo of the user. Each version appears as soon as it is done. "Use this photo" replaces the item's photo, and the old one can be restored in the same dialog. "Three new versions" starts over. The ready-made workflow makes these pictures with 1 megapixel instead of 0.6; a workflow of your own keeps its size. The photo goes to the `wardrowbe person` node, and as with new looks, the garments picture is left out or empty. Two versions name the colours and pattern from the item's tags, one goes by the photo alone. A wrong colour tag ends up in the picture, so when the colour is off, correct the tag and start over. Items with an uneven cut need the type poncho or a word such as "asymmetrical" in their description, otherwise both sides come out the same. A part outside the photo is made up by the model, so photograph the whole garment.
  - When a version is wrong, say so under "What should be different?": in your own words, with the quick fixes (sleeves, collar, fit, length, fabric, pockets, buttons) or with a colour picked from your photo. The model gets near a picked colour, and wardrowbe then shifts the cloth to exactly that one.
  - Ironing always starts from the photo you took, also when the item shows an ironed version by now.
  - After a choice, the next item with versions to choose from opens.
  - "Show the original photo" in the settings puts the photo you took below the current one. Tap it to compare both on the full screen.
- With "every morning" switched on, the worker makes the three looks once a day, from 7:00 in the user's time zone. This wakes a sleeping computer if a proxy does that. When it cannot be reached, the looks show the reason and a button to try again, and the worker tries again by itself every 15 minutes until noon. The finished morning looks are also saved as inspirations, on the Inspo board, with their pieces already listed. They stay there until you delete them, or until you delete your own photo. Looks you ask for with the button are saved there when you choose "Add to board". Liked looks stay, the others are deleted after a week.
- The worker also prepares outfits of the user's own clothes every morning, three for each occasion chosen under "Ready every morning" in the settings (casual and office at first, none switches it off). They need a location for the weather and an AI for text, and work without ComfyUI too. With a photo of the user, each also gets a picture. They wait on the Suggest page from about 7:00 in the user's time zone, and what fails is tried again every 15 minutes until noon. Those nobody chose are deleted after a week.
- "See it on you" on the Suggest page and in the week plan makes a picture of the user in that outfit. For an outfit that has been in the plan for an hour, the worker makes it by itself, at 8:50, 12:50, 16:50 and 20:50 in the user's time zone.
- Pictures are made one at a time by the worker that also tags photos, so a picture waits while an import is being tagged, and the other way round.
- Users add one photo, confirm that it shows them and that they are 18 or older, and can delete it with every picture made from it. Family members cannot open the photo or the pictures.
- Photos are uploaded to ComfyUI's temp folder, which ComfyUI empties when it starts. wardrowbe removes the finished job from ComfyUI's history.

## It does not work

| What you see | Look at |
|--------------|---------|
| No "See it on you" card on an outfit | No address is set, neither in Settings nor as `COMFYUI_URL`, or the backend log says `The ComfyUI workflow cannot be used` and why |
| "The picture server can't be reached" | Is ComfyUI running, started with `--listen`, and is its port open in the firewall? |
| "The picture took too long" | Raise `COMFYUI_TIMEOUT`, or use a smaller model |
| "The picture could not be made" | The worker log has ComfyUI's own message, for example a missing model. "Test Connection" in Settings names missing models too |
