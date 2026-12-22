// Right-click menus. Each one opens the converter UI in a new tab with an action to run.

chrome.runtime.onInstalled.addListener(() => {
  chrome.contextMenus.removeAll(() => {
    chrome.contextMenus.create({ id: "mdx-page", title: "Convert page to Markdown", contexts: ["page"] });
    chrome.contextMenus.create({ id: "mdx-selection", title: "Convert selection to Markdown", contexts: ["selection"] });
    chrome.contextMenus.create({ id: "mdx-link", title: "Convert linked file to Markdown", contexts: ["link"] });
    chrome.contextMenus.create({
      id: "mdx-media",
      title: "Convert this media to Markdown",
      contexts: ["image", "video", "audio"],
    });
  });
});

chrome.contextMenus.onClicked.addListener((info, tab) => {
  const p = new URLSearchParams();
  switch (info.menuItemId) {
    case "mdx-link":
      p.set("action", "link");
      p.set("url", info.linkUrl);
      break;
    case "mdx-media":
      p.set("action", "link");
      p.set("url", info.srcUrl);
      break;
    case "mdx-selection":
      p.set("action", "selection");
      p.set("tabId", String(tab.id));
      break;
    default:
      p.set("action", "page");
      p.set("tabId", String(tab.id));
  }
  chrome.tabs.create({ url: chrome.runtime.getURL(`popup.html?${p}`), index: (tab?.index ?? 0) + 1 });
});
