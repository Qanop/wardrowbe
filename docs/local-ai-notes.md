# ComfyUI and Ollama on one small graphics card

Notes for any project that sends work to its own ComfyUI and Ollama. Everything under "measured" was run on 2026-12-23. The rest is marked.

**In short:** one laptop with 6 GB of graphics memory can read photos, plan with a language model and edit photos of a person, as long as only one of the two programs uses the card at a time.

| Part | What was used |
|------|---------------|
| Computer | Windows laptop, NVIDIA RTX 4050 Laptop (6 GB), 24 GB RAM |
| Language and photo reading | Ollama 0.40.25 with `gemma3:4b` |
| Pictures | ComfyUI 0.49.3 (Desktop app) with FLUX.2 klein 4B FP8 |
| Caller | A Python app elsewhere on the home network |

```mermaid
flowchart LR
  A[Your app] -->|1. question or photo| O[Ollama :11434]
  A -->|2. unload the model| O
  A -->|3. photos + workflow| C[ComfyUI :8188]
  C -->|4. finished picture| A
  A -->|5. free the memory| C
  O -.-|same 6 GB, never both| C
```

## Set it up

### Ollama

1. Install it and pull the model: `ollama pull gemma3:4b`.
2. Set these environment variables for the Ollama server and restart it:

   | Variable | Value | Why |
   |----------|-------|-----|
   | `OLLAMA_HOST` | `0.0.0.0:11434` | Other computers can reach it |
   | `OLLAMA_CONTEXT_LENGTH` | `8192` | The 4096 used before leaves little room: a list of 70 items alone is 3,300 tokens |
   | `OLLAMA_KEEP_ALIVE` | `5m` | Frees the card when nobody asks |
   | `OLLAMA_MAX_LOADED_MODELS` | `1` | Two models do not fit |

3. While the model is loaded, look at `ollama ps`. It must say 100% GPU. If not, lower the context length.

### ComfyUI

1. Install the Desktop app and download the files listed in [comfyui.md](comfyui.md) (about 8.3 GB).
2. Run the workflow [flux2-klein.json](../backend/app/workflows/flux2-klein.json) once on the computer itself. It needs only built-in nodes and no start flags.
3. Then set the listen address to `0.0.0.0` in Settings -> Server Configuration and restart. Install extra nodes before that, because the app may block it afterwards (unverified).

### Network and sleep

- Neither program has a login. Allow ports 11434 and 8188 in the firewall only from the addresses that need them, and never forward them from the internet.
- Give both computers fixed addresses in the router. During the tests the caller's address changed, and the prepared firewall rule would have let in the wrong computer.
- A script that sends the computer to sleep must ask ComfyUI too: `GET /queue` shows running and waiting jobs. Watching Ollama alone is not enough.
- Wake-on-LAN works well: the sleeping laptop answered 6 seconds after the magic packet. Keep its hardware address in a config file, because other computers forget it.

## Sharing the graphics card

1. Take a lock that every caller shares (Redis, or a file when there is one program).
2. Unload Ollama: `POST /api/generate` with `{"model": "...", "keep_alive": 0}`, then ask `GET /api/ps` until the list is empty.
3. Upload the pictures and queue the job in ComfyUI.
4. Free ComfyUI: `POST /free` with `{"unload_models": true, "free_memory": true}`.
5. Release the lock. The next Ollama answer took 13 seconds, because the model loads again.

The lock covers only programs that use it. A job somebody starts by hand, together with a running Ollama task, slowed one picture from about 13 to 49 seconds.

## Calling ComfyUI

| Step | Call |
|------|------|
| Upload a picture | `POST /upload/image` (form: `image`, `type=temp`) |
| Start | `POST /prompt` with `{"prompt": <workflow in API format>}` |
| Wait | `GET /history/<id>` until it has an entry |
| Fetch | `GET /view?filename=...&type=...&subfolder=...` |
| Clean up | `POST /history` with `{"delete": ["<id>"]}` |

- The workflow must be in the API format (**Export (API)**). Find nodes by their title, not their number, so that the workflow can change without a code change.
- Give every job a new seed. ComfyUI returns the cached picture for an unchanged workflow.
- End in Preview Image and upload to `temp`, so that private photos do not stay in the output folder. ComfyUI empties `temp` when it starts.

## Which picture model

| Model | Good for | Not for |
|-------|----------|---------|
| FLUX.2 klein 4B (Apache 2.0) | Changing a photo, with several reference pictures | - |
| Z-Image Turbo | New pictures from text | Anything that must keep a given person or object |

FP8 files were chosen over GGUF because of a [report from a similar laptop](https://www.reddit.com/r/StableDiffusion/comments/1p7u77k/z_image_on_6gb_vram_8gb_ram_laptop/) that GGUF Q4 is about four times slower with Z-Image. This was not measured here.

### Measured with klein 4B

| | |
|---|---|
| Size | 688 x 912, 4 steps |
| First picture | 14 to 21 seconds, with loading |
| Next pictures | 9 to 13 seconds |
| From the click in the app to the stored picture | 15 to 19 seconds, with unloading Ollama and loading the model |
| Peak memory | 4.9 to 5.3 of 6 GB |

## Prompts for editing a photo of a person

About 30 pictures of one person in one outfit (checked shirt, gray trousers), so treat this as a good start, not as proof.

| Worked | Did not work |
|--------|--------------|
| Name every garment with all colours, pattern, type and sleeve length | "blue shirt, gray pants": wrong shades and pattern |
| "No price tag, no label, no hanger" | Leaving it out: the price tag was copied onto the chest |
| "Do not add a belt or anything else that is not listed" (helps, a belt still shows up now and then) | - |
| "The feet stay as in the first picture, with the same socks or shoes" | Leaving it out: socks became shoes in 4 of 10 new poses. With it, all 4 kept the socks, one with small laces |
| The pose in words, such as "New pose: standing with both hands on the hips": 15 of 15 pictures followed it (5 poses, 3 seeds) | A depth picture of a dummy as third reference: no effect |
| Cropping the reference tightly, so that the clothes fill the picture | A board that is mostly white |
| - | "The shirt is worn untucked": ignored, or a broken picture |
| - | Longer sentences about the body shape: no visible difference |

- **The seed matters more than fine wording.** Compare prompts with the same two or three seeds, otherwise you compare luck.
- **Measure before you believe your eyes.** The person looked slimmer, but the belly was 34% of the picture width before and 34 to 35% after.
- **A wrong description ends up in the picture.** `gemma3:4b` called slim trousers "wide leg", and the picture showed them wide, although the reference photo was right. Send only checked facts (colours, pattern, type, sleeve length) and let the photo show the cut. With the same seed the trousers were slim again. The sleeve length has to stay in the text: without it, short sleeves came out long. This exact wording still needs a test with more pictures.
- A back view is invented when the garment was photographed only from the front. Say so in the interface.
- Ask for consent, keep the photo private, label the result as made by AI, and let people delete both.

## Prompts for smoothing a photo of a garment

klein 4B, 1 megapixel, one input photo, about 17 s per picture on the laptop. Tried on nine real garments on a hanger, with random seeds and judged by eye, so take it as a direction and not as a measurement.

- **Do not list details.** "Keep the sleeves, pockets, logo and buttons" adds them: trousers grew sleeves, a T-shirt a pocket, a sweater a row of buttons.
- **Name only what the garment has.** "Both legs straight next to each other" for trousers, nothing about legs for the rest.
- **"Same colours, brightness and shades" works, "exact colour and darkness" does not**: it made everything darker.
- **Naming the colour helps when the name is right.** Without it a blue top turned gray in some pictures. With a wrong name (gray for taupe trousers) the picture took the wrong colour. Make versions of both kinds and let the person choose.
- **"Symmetrical" flattens an uneven cut.** A poncho that buttons at the side became a T-shirt. "Where its left and right side differ in the picture, they stay different, and a row of buttons stays on its side" brought the buttons back, but put buttons on a sweater. Use it only for uneven garments.
- **What the photo cuts off is made up**, such as a hem or a sleeve outside the frame.
- **Labels and small text are never right.** The model writes something that looks like a label.
- **The seed changes a lot.** The same text gave a good and a bad picture of the same garment, so offer several and a retry.

## Prompts for trying on a piece from a shop photo

klein 4B, about 27 s for both pictures on the laptop. About twenty pictures of one person, judged by eye. The two photos with a model were made by AI, the garments on hangers are real.

- **Cut the garment out first.** Given a photo of a model in a jacket, the person also got the model's T-shirt and trousers. Asking to take only the listed clothes did not stop it. A first picture of the garment alone did, and the clothes it was photographed with no longer matter.
- **Not for shoes.** Cut out of a photo with legs, short boots became tall ones with the trousers as their shaft, whatever the wording. Straight from the photo they were exact, but trousers in that photo came along and the colour of the shirt could change.
- **Say what stays.** "The person keeps wearing the other clothes from the first picture, in the same colours" kept the trousers in six of six pictures of garments. Without it they turned black once.
- **It says nothing about the size.** The model draws every piece as if it fits.

## Getting usable answers from a small language model

1. **Send a JSON schema** as `response_format` (`{"type": "json_schema", "json_schema": {"name": "...", "schema": {...}}}`) to `/v1/chat/completions`. It also works together with a photo.
2. **Fall back.** Some servers refuse it with 400, 422 or 500. Ask again without it, and do not count that as a failed try.
3. **Allow null only where the prompt does.** A small model takes every way out: with null allowed, it skipped required fields. The other way round, forbidding null makes it guess what it cannot see.
4. **Do not close lists that may miss something.** With a fixed list of clothing types, an unknown piece is forced into a wrong one. Keep such a field open and check it in code.
5. **Read answers generously.** "pale-pink" means pink.
6. **Let the model read and pick, and let code judge.** Rules, limits and sums belong in code.

### Measured on 30 clothing photos

| | Every required field filled | Right type |
|---|---|---|
| 2B model (`qwen3-vl:2b-instruct`), free format | 19 | 27 |
| 2B model, JSON schema | 27 | 28 |
| `gemma3:4b`, JSON schema | 30 | 28 |

`gemma3:4b` needed about 5 seconds per photo. For picking outfits from a list, both models answered in a readable way without the schema too.

## Checklist for the next project

1. Measure the free graphics memory, then pick one language model and one picture model that each fit alone.
2. Get one picture by hand in ComfyUI, export the API format, and name the nodes your code fills in.
3. Open the two ports only for the calling computer and test them from there.
4. Build the shared lock and the unload steps before the first feature. Adding them later means touching every call.
5. Make 6 to 9 test pictures with fixed seeds, change one sentence at a time, and write down what broke.
6. Send a JSON schema for every model answer and count filled fields and right answers on about 30 examples.
7. Keep the computer awake while ComfyUI has jobs, and wake it with Wake-on-LAN.

## Testing it yourself

- Free photos of everyday clothes with labels: [clothing-dataset-small](https://github.com/alexeygrigorev/clothing-dataset-small) (CC0).
- Run the same photos with and without a change, and swap the order once. The second run is faster only because of the cache.
- Write a small stand-in for ComfyUI for automatic tests. Use the real one for the look of the pictures.

## Sources

[FLUX.2 klein in ComfyUI](https://docs.comfy.org/tutorials/flux/flux-2-klein) | [klein 4B FP8](https://huggingface.co/black-forest-labs/FLUX.2-klein-4b-fp8) | [text encoder](https://huggingface.co/Comfy-Org/flux2-klein-4B) | [Ollama structured outputs](https://docs.ollama.com/capabilities/structured-outputs) | [Z-Image](https://github.com/Tongyi-MAI/Z-Image)
