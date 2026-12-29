// Both ways in give access to the page the user is on, and to no other.

chrome.runtime.onInstalled.addListener(() => {
  chrome.contextMenus.create({ id: 'try-on', title: 'See it on me', contexts: ['image'] });
});

// The panel reads this when it opens, and hears of it when it already is.
function show(tab, photo) {
  // Before anything that waits, or Chrome no longer takes it for an answer to the click.
  chrome.sidePanel.open({ tabId: tab.id });
  chrome.storage.session.set({ request: { tabId: tab.id, photo, at: Date.now() } });
}

chrome.action.onClicked.addListener((tab) => show(tab, null));
chrome.contextMenus.onClicked.addListener((info, tab) => show(tab, info.srcUrl ?? null));
