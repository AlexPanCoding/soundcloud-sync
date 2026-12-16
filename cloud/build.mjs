// public/: the phone page and its files, copied from the app's own (one page for the Mac and the cloud).
import {mkdirSync, copyFileSync, existsSync} from 'node:fs';
const top = new URL('../', import.meta.url).pathname, out = new URL('./public/', import.meta.url).pathname;
mkdirSync(out + 'm', {recursive: true});
for (const [from, to] of [['m.html', 'm/index.html'], ['sw.js', 'm/sw.js'], ['manifest.webmanifest', 'm/manifest.webmanifest'],
  ['icon.png', 'icon.png'], ['icon.svg', 'icon.svg'], ['apple-touch-icon.png', 'apple-touch-icon.png']])
  if (existsSync(top + from)) copyFileSync(top + from, out + to);
console.log('public/ ready');
