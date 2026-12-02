// Adds an "Animes" entry under "Séries" in Seerr's sidebar and mobile menu.
// It links to the TMDB "anime" keyword (210024) discover page.
// Seerr has no setting for this, so we patch the built Next.js bundle.
// The script runs at every container start (see docker-compose.yml) because
// image updates replace the bundle. It is idempotent, and if Seerr's code
// changes it logs a warning and leaves the file untouched.
const fs = require('fs');
const path = require('path');

const ROOT = '/app/.next';
const HREF = '/discover/tv/keyword?keywords=210024';
const MARK = 'keywords=210024",';

function walk(dir, out = []) {
  for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
    const p = path.join(dir, e.name);
    if (e.isDirectory()) walk(p, out);
    else if (e.name.endsWith('.js')) out.push(p);
  }
  return out;
}

// Copy the "Séries" menu entry and change its href, label and active regexp.
const browseTvEntry =
  /\{href:"\/discover\/tv",(messagesKey:"browsetv"|content:([\w$]+)\.formatMessage\(([\w$.]+)\.browsetv\)),(.*?)activeRegExp:\/\^\\\/discover\\\/tv\$\/\}/g;

let patched = 0;
for (const file of walk(ROOT)) {
  let src = fs.readFileSync(file, 'utf8');
  if (!src.includes('browsetv') || src.includes(MARK)) continue;
  const before = src;

  src = src.replace(
    /("components\.Layout\.Sidebar",\{[^}]*?browsetv:"Series",)/,
    '$1animes:"Animes",'
  );
  src = src.replace(browseTvEntry, (m, key, intl, msgs, rest) => {
    const label = key.startsWith('messagesKey')
      ? 'messagesKey:"animes"'
      : `content:${intl}.formatMessage(${msgs}.animes)`;
    return `${m},{href:"${HREF}",${label},${rest}activeRegExp:/^\\/discover\\/tv\\/keyword/}`;
  });

  if (src !== before) {
    fs.writeFileSync(file, src);
    patched++;
    console.log(`[animes-menu] patched ${path.relative(ROOT, file)}`);
  }
}
console.log(
  patched
    ? `[animes-menu] ${patched} file(s) patched`
    : '[animes-menu] nothing to patch (already patched or Seerr code changed)'
);
