// Adds "Animes" and "Tendances animes" entries under "Séries" in Seerr's
// sidebar and mobile menu. Seerr has no setting for this, so we patch the
// built Next.js bundle.
//
// - Animes: the Series discover page filtered on the TMDB "anime" keyword
//   (210024). It keeps all the Series filters and sorts.
// - Tendances animes: the same, limited to shows first aired in the last
//   6 months and sorted by TMDB popularity.
//
// Menu highlighting uses the full URL (router.asPath), so Séries, Animes and
// Tendances animes are told apart by their query string.
//
// The script runs at every container start (see docker-compose.yml) because
// image updates replace the bundle. It is idempotent, and if Seerr's code
// changes it logs a warning and leaves the files untouched.
const fs = require('fs');
const path = require('path');

const ROOT = '/app/.next';
const KW = '210024';
const MARK = '/*animes-menu-v2*/';

const ANIMES_HREF = `"/discover/tv?keywords=${KW}"`;
// Evaluated in the browser/server when the bundle loads: the first day of
// the month, 6 months ago.
const TRENDS_HREF =
  `"/discover/tv?keywords=${KW}&sortBy=popularity.desc&firstAirDateGte="+` +
  '(function(){var d=new Date();d.setDate(1);d.setMonth(d.getMonth()-6);return d.toISOString().slice(0,10)})()';

const isTv = 'p.split("#")[0]';
const MATCH = {
  series: `function(p){p=${isTv};return/^\\/discover\\/tv(\\?|$)/.test(p)&&!/keywords=${KW}/.test(p)}`,
  animes: `function(p){p=${isTv};return/^\\/discover\\/tv(\\/keyword)?\\?/.test(p)&&/keywords=${KW}/.test(p)&&!/firstAirDateGte=/.test(p)}`,
  trends: `function(p){p=${isTv};return/^\\/discover\\/tv\\?/.test(p)&&/keywords=${KW}/.test(p)&&/firstAirDateGte=/.test(p)}`,
};

function walk(dir, out = []) {
  for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
    const p = path.join(dir, e.name);
    if (e.isDirectory()) walk(p, out);
    else if (e.name.endsWith('.js')) out.push(p);
  }
  return out;
}

// The "Séries" menu entry, in both menu shapes (sidebar uses messagesKey,
// mobile menu uses content:intl.formatMessage(messages.browsetv)).
const browseTvEntry =
  /\{href:"\/discover\/tv",(messagesKey:"browsetv"|content:([\w$]+)\.formatMessage\(([\w$.]+)\.browsetv\)),(.*?)activeRegExp:\/\^\\\/discover\\\/tv\$\/\}/g;

let patched = 0;
for (const file of walk(ROOT)) {
  let src = fs.readFileSync(file, 'utf8');
  if (src.includes(MARK)) continue;
  if (src.includes(`keywords=${KW}",messagesKey`) || src.includes(`keywords=${KW}",content`)) {
    console.warn(`[animes-menu] ${file} has an older patch; recreate the container to reset it`);
    continue;
  }
  if (!src.includes('href:"/discover/tv"')) continue;
  const before = src;

  src = src.replace(
    /("components\.Layout\.Sidebar",\{[^}]*?browsetv:"Series",)/,
    '$1animes:"Animes",animestrends:"Tendances animes",'
  );

  let entries = 0;
  src = src.replace(browseTvEntry, (m, key, intl, msgs, rest) => {
    entries++;
    const label = (k) =>
      key.startsWith('messagesKey')
        ? `messagesKey:"${k}"`
        : `content:${intl}.formatMessage(${msgs}.${k})`;
    const entry = (href, k, match) =>
      `{href:${href},${label(k)},${rest}activeMatch:${match},activeRegExp:/^\\/discover\\/tv/}`;
    const series = m.replace(/activeRegExp:/, `activeMatch:${MATCH.series},activeRegExp:`);
    return `${series},${entry(ANIMES_HREF, 'animes', MATCH.animes)},${entry(TRENDS_HREF, 'animestrends', MATCH.trends)}`;
  });

  // Let entries with activeMatch decide from the full URL.
  src = src.replace(
    /([\w$]+)\.pathname\.match\(([\w$]+)\.activeRegExp\)/g,
    '($2.activeMatch?$2.activeMatch($1.asPath||""):$1.pathname.match($2.activeRegExp))'
  );

  if (entries && src !== before) {
    fs.writeFileSync(file, MARK + src);
    patched++;
    console.log(`[animes-menu] patched ${path.relative(ROOT, file)} (${entries} menu(s))`);
  }
}
console.log(
  patched
    ? `[animes-menu] ${patched} file(s) patched`
    : '[animes-menu] nothing to patch (already patched or Seerr code changed)'
);
