// Talks to the user's own Wardrowbe, as the user who is signed in to it in this browser.
// The session is asked for when it is needed and is never stored.

const MAX_SIDE = 2000;

const MESSAGES = {
  SIGNED_OUT: 'Sign in to Wardrowbe in this browser first.',
  UNREACHABLE: "Wardrowbe can't be reached. Check the address and your connection.",
  NOT_WARDROWBE: "This address answers, but it isn't Wardrowbe.",
  NO_APP_ACCESS: 'Chrome needs your permission to talk to your Wardrowbe.',
  NO_PHOTO_ACCESS: 'Chrome needs your permission to read photos from this shop.',
  PHOTO_FAILED: "This photo couldn't be loaded. Try another one.",
  NO_CLOTHES_FOUND: 'No clothes were found in this photo. Choose the type and color yourself.',
  AI_VISION_DISABLED: 'Reading photos is turned off. Choose the type and color yourself.',
  AI_BUSY_WITH_PICTURE:
    'The AI is making a picture right now. Choose the type and color yourself, or try again in a few minutes.',
  TRY_ON_DISABLED: "Try-on pictures aren't set up on your Wardrowbe.",
  TRY_ON_NEEDS_PHOTO: 'Add a photo of yourself in Wardrowbe first.',
  COMFYUI_UNREACHABLE: "The computer that makes the pictures can't be reached. It may be switched off.",
  COMFYUI_TIMED_OUT: 'The picture took too long. Please try again later.',
  COMFYUI_FAILED: 'The picture could not be made. Please try again.',
};

export class AppError extends Error {
  constructor(code, detail) {
    super(MESSAGES[code] ?? (typeof detail === 'string' ? detail : 'Something went wrong. Please try again.'));
    this.code = code;
  }
}

export const messageFor = (code) => new AppError(code).message;

/** "wardrobe.example.com/dashboard" -> "https://wardrobe.example.com". Null when it is no address. */
export function appOrigin(typed) {
  const text = typed.trim();
  if (!text) return null;
  try {
    const url = new URL(/^[a-z]+:\/\//i.test(text) ? text : `https://${text}`);
    return /^https?:$/.test(url.protocol) ? url.origin : null;
  } catch {
    return null;
  }
}

export class App {
  constructor(origin) {
    this.origin = origin;
    this.token = null;
  }

  async signIn() {
    let response;
    try {
      response = await fetch(`${this.origin}/api/auth/session`, { credentials: 'include' });
    } catch {
      // A login page in front of the app, on another address, also ends here.
      throw new AppError('UNREACHABLE');
    }
    const session = await response.json().catch(() => null);
    if (!response.ok || session === null || typeof session !== 'object') {
      throw new AppError(response.redirected ? 'SIGNED_OUT' : 'NOT_WARDROWBE');
    }
    if (!session.accessToken) throw new AppError('SIGNED_OUT');
    this.token = session.accessToken;
  }

  async request(path, { method = 'GET', json, form } = {}, retry = true) {
    if (!this.token) await this.signIn();
    let response;
    try {
      response = await fetch(`${this.origin}/api/v1${path}`, {
        method,
        credentials: 'include',
        headers: {
          Authorization: `Bearer ${this.token}`,
          ...(json && { 'Content-Type': 'application/json' }),
        },
        body: json ? JSON.stringify(json) : form,
      });
    } catch {
      throw new AppError('UNREACHABLE');
    }
    if (response.status === 401) {
      this.token = null;
      if (retry) return this.request(path, { method, json, form }, false);
      throw new AppError('SIGNED_OUT');
    }
    const body = await response.json().catch(() => null);
    if (!response.ok) throw new AppError(body?.error_code, body?.detail);
    return body;
  }

  /** The app gives addresses of pictures without its own. */
  picture(path) {
    return new URL(path, this.origin).href;
  }

  me() {
    return this.request('/try-on/photo');
  }

  readPiece(photo) {
    return this.request('/inspo/buy-check/photo', { method: 'POST', form: photoForm(photo) });
  }

  buyCheck(piece) {
    return this.request('/inspo/buy-check', { method: 'POST', json: piece });
  }

  pictures() {
    return this.request('/try-on/shop');
  }

  tryOn(photo, piece, itemIds) {
    const form = photoForm(photo);
    form.append('type', piece.type);
    form.append('color', piece.color);
    if (piece.pattern) form.append('pattern', piece.pattern);
    for (const id of itemIds) form.append('item_ids', id);
    return this.request('/try-on/shop', { method: 'POST', form });
  }

  again(id) {
    return this.request(`/try-on/shop/${id}/again`, { method: 'POST' });
  }

  remove(id) {
    return this.request(`/try-on/shop/${id}`, { method: 'DELETE' });
  }
}

function photoForm(photo) {
  const form = new FormData();
  form.append('image', photo, 'shop.jpg');
  return form;
}

/** The shop's photo as a JPEG, as shops also serve formats the app does not read. */
export async function loadPhoto(url) {
  try {
    const response = await fetch(url, { credentials: 'omit' });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const bitmap = await createImageBitmap(await response.blob());
    const scale = Math.min(1, MAX_SIDE / Math.max(bitmap.width, bitmap.height));
    const canvas = new OffscreenCanvas(
      Math.round(bitmap.width * scale),
      Math.round(bitmap.height * scale),
    );
    const context = canvas.getContext('2d');
    // Cut-outs without a background would turn black.
    context.fillStyle = '#fff';
    context.fillRect(0, 0, canvas.width, canvas.height);
    context.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
    bitmap.close();
    return await canvas.convertToBlob({ type: 'image/jpeg', quality: 0.92 });
  } catch {
    throw new AppError('PHOTO_FAILED');
  }
}
