'use strict';
const tabId = Number(location.hash.slice(1));
const button = document.querySelector('#toggle');
const statusLine = document.querySelector('#status');
const lines = document.querySelector('#lines');
const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
const speechOptions = {langs: ['ja-JP'], processLocally: true};
const pair = {sourceLanguage: 'ja', targetLanguage: 'zh-Hans'};
let session;
let starting = false;

function stop(message) {
  const current = session;
  session = null;
  if (current) {
    clearTimeout(current.restart);
    current.recognizer?.abort();
    current.stream?.getTracks().forEach(track => track.stop());
    current.audio.close().catch(() => {});
    current.translator?.destroy();
  }
  lines.replaceChildren();
  button.textContent = '开始字幕';
  statusLine.textContent = message;
}

function showResult(current, rows, index, result) {
  const text = result[0].transcript.trim();
  if (!text) return;
  const atEnd = lines.scrollHeight - lines.clientHeight - lines.scrollTop < 40;
  let row = rows.get(index);
  if (!row) {
    const article = document.createElement('article');
    const ja = document.createElement('p');
    const zh = document.createElement('p');
    ja.className = 'ja';
    zh.className = 'zh';
    article.append(ja, zh);
    lines.append(article);
    row = {ja, zh, busy: false, text: ''};
    rows.set(index, row);
    if (lines.children.length > 30) lines.firstElementChild.remove();
  }
  row.ja.textContent = row.text = text;
  if (atEnd) lines.scrollTop = lines.scrollHeight;
  if (!row.busy) void translate(current, row);
  if (result.isFinal) rows.delete(index);
}

async function translate(current, row) {
  row.busy = true;
  try {
    while (session === current && row.ja.isConnected) {
      const original = row.text;
      const translated = await current.translator.translate(original);
      if (session !== current) return;
      const atEnd = lines.scrollHeight - lines.clientHeight - lines.scrollTop < 40;
      row.zh.textContent = translated;
      if (atEnd) lines.scrollTop = lines.scrollHeight;
      if (row.text === original) break;
    }
  } catch (error) {
    if (session === current) stop('翻译中断：' + error.message);
  } finally {
    row.busy = false;
  }
}

function listen(current) {
  if (current !== session) return;
  const recognizer = current.recognizer = new Recognition();
  const rows = new Map();
  recognizer.lang = 'ja-JP';
  recognizer.processLocally = true;
  recognizer.continuous = true;
  recognizer.interimResults = true;
  recognizer.onresult = event => {
    if (session !== current) return;
    for (let i = event.resultIndex; i < event.results.length; i++) {
      showResult(current, rows, i, event.results[i]);
    }
  };
  recognizer.onerror = event => {
    if (session === current && event.error !== 'no-speech') stop('日语识别中断：' + event.error);
  };
  recognizer.onend = () => {
    if (session === current) current.restart = setTimeout(() => listen(current), 350);
  };
  try {
    recognizer.start(current.stream.getAudioTracks()[0]);
  } catch (error) {
    stop('无法识别标签页音频：' + error.message);
  }
}

async function start() {
  if (!Recognition?.available || !Recognition.install || !window.Translator) {
    statusLine.textContent = '此浏览器缺少本机识别或翻译功能，请使用新版桌面 Google Chrome。';
    return;
  }
  starting = button.disabled = true;
  const current = session = {audio: new AudioContext()};
  try {
    await current.audio.resume();
    const speech = await Recognition.available(speechOptions);
    if (speech === 'unavailable') throw Error('这台电脑上的 Chrome 暂不支持本机日语识别。');
    if (speech !== 'available') {
      statusLine.textContent = '正在准备日语语音包，请保持窗口打开…';
      if (!(await Recognition.install(speechOptions))) throw Error('日语语音包未安装，请重试。');
      // A long download consumes the initial gesture needed by Translator.create.
      stop('日语语音包已就绪，请再点一次开始字幕。');
      return;
    }
    statusLine.textContent = '正在准备日中翻译模型…';
    if (await Translator.availability(pair) === 'unavailable') throw Error('此浏览器不支持本机日中翻译。');
    current.translator = await Translator.create(pair);
    const id = await chrome.tabCapture.getMediaStreamId({targetTabId: tabId});
    current.stream = await navigator.mediaDevices.getUserMedia({
      audio: {mandatory: {chromeMediaSource: 'tab', chromeMediaSourceId: id}}, video: false
    });
    current.source = current.audio.createMediaStreamSource(current.stream);
    current.source.connect(current.audio.destination);
    current.stream.getAudioTracks()[0].onended = () => {
      if (session === current) stop('会议标签页的声音采集已结束。');
    };
    button.textContent = '停止字幕';
    statusLine.textContent = '正在听会议原声 · 本机翻译';
    listen(current);
  } catch (error) {
    stop('无法开始字幕：' + error.message);
  } finally {
    starting = button.disabled = false;
  }
}
button.onclick = () => {
  if (starting) return;
  if (session) stop('字幕已停止并清空。');
  else void start();
};
chrome.tabs.onRemoved.addListener(id => { if (id === tabId) window.close(); });
window.addEventListener('pagehide', () => stop('字幕已停止。'));
