import { App, AppError, appOrigin, loadPhoto, messageFor } from './app.js';
import { findPhotos } from './page-photos.js';
import { COLORS, PATTERNS, TYPES } from './vocabulary.js';

const POLL_MS = 4000;
const $ = (id) => document.getElementById(id);
const words = (value) => value.charAt(0).toUpperCase() + value.slice(1).replaceAll('-', ' ');

let app = null;
let tabId = null;
// The photo in use. `file` is set once it is loaded.
let chosen = null;
let polling = null;

function element(tag, properties = {}, ...children) {
  const node = Object.assign(document.createElement(tag), properties);
  node.append(...children);
  return node;
}

// ---------------------------------------------------------------- problems

function showProblem(error, action) {
  $('problem-text').textContent = error instanceof AppError ? error.message : messageFor();
  if (!(error instanceof AppError)) console.error(error);
  if (!action && ['SIGNED_OUT', 'UNREACHABLE', 'TRY_ON_NEEDS_PHOTO'].includes(error.code) && app) {
    const page = error.code === 'TRY_ON_NEEDS_PHOTO' ? '/dashboard/inspo' : '/dashboard';
    action = { label: 'Open Wardrowbe', run: () => chrome.tabs.create({ url: app.origin + page }) };
  }
  $('problem-action').hidden = !action;
  if (action) {
    $('problem-action').textContent = action.label;
    $('problem-action').onclick = action.run;
  }
  $('problem').hidden = false;
}

const clearProblem = () => ($('problem').hidden = true);

/** Runs a click's work with the button off, and shows what went wrong. */
async function busy(button, work) {
  clearProblem();
  button.disabled = true;
  try {
    await work();
  } catch (error) {
    showProblem(error);
  } finally {
    button.disabled = false;
    updateButtons();
  }
}

// ---------------------------------------------------------------- connecting

function showConnect() {
  clearTimeout(polling);
  $('main').hidden = $('settings').hidden = true;
  $('connect').hidden = false;
  $('address').value = app?.origin ?? '';
  $('address').focus();
}

$('settings').onclick = showConnect;

$('connect').onsubmit = async (event) => {
  event.preventDefault();
  clearProblem();
  const origin = appOrigin($('address').value);
  if (!origin) return showProblem(new AppError('', 'This is not a web address.'));
  // First, as Chrome only asks in answer to a click.
  if (!(await chrome.permissions.request({ origins: [`${origin}/*`] }))) {
    return showProblem(new AppError('NO_APP_ACCESS'));
  }
  app = new App(origin);
  await chrome.storage.local.set({ origin });
  await start();
};

async function start() {
  clearProblem();
  try {
    await app.signIn();
    const me = await app.me();
    if (!me.enabled) throw new AppError('TRY_ON_DISABLED');
    $('connect').hidden = true;
    $('main').hidden = $('settings').hidden = false;
    if (!me.image_url) showProblem(new AppError('TRY_ON_NEEDS_PHOTO'));
    await Promise.all([openRequested(), refreshPictures()]);
  } catch (error) {
    showConnect();
    showProblem(error);
  }
}

// Back from signing in or from adding a photo in another tab.
document.addEventListener('visibilitychange', () => {
  if (!document.hidden && app && $('main').hidden && !$('problem').hidden) start();
});

// ---------------------------------------------------------------- 1. the photo

async function scan(photo = null) {
  let urls = [];
  let readable = true;
  try {
    const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
    tabId = tab?.id ?? tabId;
    const [answer] = await chrome.scripting.executeScript({ target: { tabId }, func: findPhotos });
    urls = answer.result ?? [];
  } catch {
    // Opened on another page than the one the user clicked the icon on.
    readable = false;
  }
  if (photo) urls = [photo, ...urls.filter((url) => url !== photo)];
  $('photos').replaceChildren(
    ...urls.map((url, index) => {
      const button = element(
        'button',
        { type: 'button', onclick: () => choose(url) },
        element('img', { src: url, alt: `Photo ${index + 1}`, referrerPolicy: 'no-referrer' }),
      );
      button.dataset.url = url;
      button.setAttribute('aria-pressed', String(url === chosen?.url));
      return element('li', {}, button);
    }),
  );
  $('no-photos').hidden = urls.length > 0;
  $('no-photos').textContent = readable
    ? 'No large photos found. Scroll to the product photos and look again, or right-click a photo and choose "See it on me".'
    : 'Click the Wardrowbe icon in the toolbar while you are on the shop\'s page.';
}

$('rescan').onclick = () => {
  clearProblem();
  scan();
};

async function mayRead(url, ask) {
  if (url.startsWith('data:')) return true;
  const permission = { origins: [`${new URL(url).origin}/*`] };
  return ask ? chrome.permissions.request(permission) : chrome.permissions.contains(permission);
}

/** `ask` only in answer to a click, or Chrome refuses to ask for the permission. */
async function choose(url, ask = true) {
  clearProblem();
  const mine = { url, file: null };
  const allowed = mayRead(url, ask);
  chosen = mine;
  for (const button of document.querySelectorAll('#photos button')) {
    button.setAttribute('aria-pressed', String(button.dataset.url === url));
  }
  $('piece').hidden = false;
  $('garments').replaceChildren();
  $('answer').replaceChildren();
  fill({});
  $('reading').hidden = false;
  try {
    if (!(await allowed)) throw new AppError('NO_PHOTO_ACCESS');
    const file = await loadPhoto(url);
    if (chosen !== mine) return;
    mine.file = file;
    const { garments } = await app.readPiece(file);
    if (chosen !== mine) return;
    showGarments(garments);
  } catch (error) {
    if (chosen !== mine) return;
    showProblem(
      error,
      error.code === 'NO_PHOTO_ACCESS'
        ? { label: 'Allow and use this photo', run: () => choose(url) }
        : undefined,
    );
  } finally {
    if (chosen === mine) {
      $('reading').hidden = true;
      updateButtons();
    }
  }
}

// ---------------------------------------------------------------- 2. the piece

function options(select, values, none) {
  select.append(
    element('option', { value: '', textContent: none }),
    ...values.map((value) => element('option', { value, textContent: words(value) })),
  );
  select.onchange = () => {
    $('answer').replaceChildren();
    updateButtons();
  };
}
options($('type'), TYPES, 'Choose');
options($('color'), COLORS, 'Choose');
options($('pattern'), PATTERNS, 'Not sure');

function fill({ type, color, pattern }) {
  $('type').value = type ?? '';
  $('color').value = color ?? '';
  $('pattern').value = pattern ?? '';
  $('answer').replaceChildren();
  updateButtons();
}

const piece = () => ({
  type: $('type').value,
  color: $('color').value,
  pattern: $('pattern').value || null,
});

function updateButtons() {
  const { type, color } = piece();
  $('check').disabled = !(type && color);
  $('try').disabled = !(type && color && chosen?.file);
}

const describe = ({ type, color, pattern }) =>
  [color, pattern !== 'solid' && pattern, type]
    .filter(Boolean)
    .map((word, index) => (index ? word.replaceAll('-', ' ') : words(word)))
    .join(' ');

/** A model on the photo wears more than the piece for sale. */
function showGarments(garments) {
  const use = (garment, button) => {
    for (const other of $('garments').children) other.setAttribute('aria-pressed', String(other === button));
    fill(garment);
  };
  const buttons = garments.map((garment) => {
    const button = element('button', { type: 'button', textContent: describe(garment) });
    button.onclick = () => use(garment, button);
    return button;
  });
  if (garments.length > 1) $('garments').replaceChildren(...buttons);
  use(garments[0], buttons[0]);
}

async function tryOn(itemIds) {
  const { pictures } = await app.tryOn(chosen.file, piece(), itemIds);
  showPictures(pictures);
  $('results').scrollIntoView({ behavior: 'smooth' });
}

$('try').onclick = () => busy($('try'), () => tryOn([]));

const ownItem = (item) =>
  element('img', {
    src: item.thumbnail_url ? app.picture(item.thumbnail_url) : 'icons/icon-48.png',
    alt: item.name || words(item.type),
    title: item.name || words(item.type),
  });

$('check').onclick = () =>
  busy($('check'), async () => {
    const asked = chosen;
    const { matches, outfit_total: total, outfits } = await app.buyCheck(piece());
    if (chosen !== asked) return;
    const parts = [
      element('p', {
        textContent: matches.length ? 'You already own something similar:' : 'You own nothing similar.',
      }),
    ];
    if (matches.length) parts.push(element('div', { className: 'outfit' }, ...matches.map(ownItem)));
    if (total !== null) {
      parts.push(
        element('p', {
          textContent: total
            ? `It makes ${total} new ${total === 1 ? 'outfit' : 'outfits'} with your clothes:`
            : 'It makes no new outfits with your clothes.',
        }),
      );
    }
    for (const [index, outfit] of outfits.entries()) {
      const button = element('button', { type: 'button', textContent: 'See it on me' });
      button.setAttribute('aria-label', `See it on me with outfit ${index + 1}`);
      button.disabled = !chosen?.file;
      button.onclick = () => busy(button, () => tryOn(outfit.map((item) => item.id)));
      parts.push(element('div', { className: 'outfit' }, ...outfit.map(ownItem), button));
    }
    $('answer').replaceChildren(...parts);
  });

// ---------------------------------------------------------------- the pictures

function pictureCard(picture) {
  const name = describe(picture.piece);
  const card = element('li', {}, element('strong', { textContent: name }));
  if (picture.image_url) {
    const url = app.picture(picture.image_url);
    card.append(
      element(
        'a',
        { href: url, target: '_blank', rel: 'noreferrer', title: 'Open full size' },
        element('img', { src: url, alt: `You in: ${name}` }),
      ),
    );
  }
  if (picture.status === 'working') {
    card.append(
      element('p', { className: 'busy', textContent: 'Making the picture. You can keep shopping.' }),
    );
  }
  if (picture.status === 'failed') {
    card.append(element('p', { className: 'problem', textContent: messageFor(picture.error_code) }));
  }
  if (picture.items.length) {
    card.append(
      element('p', { className: 'hint', textContent: 'Worn with your own clothes:' }),
      element('div', { className: 'outfit' }, ...picture.items.map(ownItem)),
    );
  }
  const act = (textContent, work) => {
    const button = element('button', { type: 'button', textContent });
    button.setAttribute('aria-label', `${textContent}: ${name}`);
    button.onclick = () =>
      busy(button, async () => {
        await work();
        await refreshPictures();
      });
    return button;
  };
  const row = element('div', { className: 'chips' });
  if (picture.status !== 'working') row.append(act('Try again', () => app.again(picture.id)));
  row.append(act(picture.status === 'working' ? 'Stop' : 'Delete', () => app.remove(picture.id)));
  card.append(row);
  return card;
}

// Signed addresses differ on every answer, so only a real change draws the list again.
let drawn = '';
function showPictures(pictures) {
  const state = JSON.stringify(
    pictures.map(({ id, status, error_code, image_url }) => [id, status, error_code, image_url?.split('?')[0]]),
  );
  if (state !== drawn) $('pictures').replaceChildren(...pictures.map(pictureCard));
  drawn = state;
  $('results').hidden = pictures.length === 0;
  clearTimeout(polling);
  if (pictures.some(({ status }) => status === 'working')) polling = setTimeout(poll, POLL_MS);
}

async function refreshPictures() {
  showPictures((await app.pictures()).pictures);
}

async function poll() {
  try {
    await refreshPictures();
  } catch {
    // The connection is back in a moment, or the next click says what is wrong.
    polling = setTimeout(poll, POLL_MS * 4);
  }
}

// ---------------------------------------------------------------- opening

/** What the user clicked in the shop: the icon, or a photo. */
async function openRequested() {
  const { request } = await chrome.storage.session.get('request');
  tabId = request?.tabId ?? tabId;
  await scan(request?.photo);
  // That click was for the panel, so Chrome would not let it ask for the photo too.
  if (request?.photo) choose(request.photo, false);
}

chrome.storage.session.onChanged.addListener(() => {
  if (!$('main').hidden) openRequested();
});

const { origin } = await chrome.storage.local.get('origin');
if (origin) {
  app = new App(origin);
  await start();
} else {
  showConnect();
}
