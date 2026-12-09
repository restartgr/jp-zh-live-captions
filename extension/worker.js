chrome.action.onClicked.addListener(async tab => {
  if (!tab.id) return;
  const url = chrome.runtime.getURL('captions.html#' + tab.id);
  const pages = await chrome.tabs.query({url: chrome.runtime.getURL('captions.html') + '*'});
  const same = pages.find(page => page.url === url);
  if (same) {
    await chrome.windows.update(same.windowId, {focused: true});
    return;
  }
  await chrome.windows.create({url, type: 'popup', width: 540, height: 410});
});
