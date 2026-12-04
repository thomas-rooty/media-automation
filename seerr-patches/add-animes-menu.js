// Adds an "Animes" section to Seerr. Seerr has no setting for this, so we
// patch the built Next.js bundle.
//
// - Menu: an "Animes" entry under "Séries" (sidebar and mobile menu). It opens
//   the Series discover page filtered on the TMDB "anime" keyword (210024), so
//   it keeps all the Series filters and sorts. Menu highlighting uses the full
//   URL (router.asPath), so Séries and Animes are told apart by the query.
// - Films, Séries and Animes pages: a "Tous / 🔥 Tendances" switch next to the
//   sort menu. Tendances = titles released in the last 6 months, sorted by
//   TMDB popularity (Series trends leave animes out). The page title follows:
//   "Tendances films", "Tendances séries", "Animes", "Tendances animes".
//
// The script runs at every container start (see docker-compose.yml) because
// image updates replace the bundle. It is idempotent, and if Seerr's code
// changes it logs a warning and leaves the files untouched.
const fs = require('fs');
const path = require('path');

const ROOT = '/app/.next';
const KW = '210024';
const MARK = '/*animes-menu-v4*/';

const ANIMES_HREF = `"/discover/tv?keywords=${KW}"`;
const isTv = 'p.split("#")[0]';
const MATCH = {
  series: `function(p){p=${isTv};return/^\\/discover\\/tv(\\?|$)/.test(p)&&!/[?&]keywords=${KW}/.test(p)}`,
  animes: `function(p){p=${isTv};return/^\\/discover\\/tv(\\/keyword)?\\?/.test(p)&&/[?&]keywords=${KW}/.test(p)}`,
};

function walk(dir, out = []) {
  for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
    const p = path.join(dir, e.name);
    if (e.isDirectory()) walk(p, out);
    else if (e.name.endsWith('.js')) out.push(p);
  }
  return out;
}

// ------------------------------------------------------------------ menu ---

// The "Séries" menu entry, in both menu shapes (sidebar uses messagesKey,
// mobile menu uses content:intl.formatMessage(messages.browsetv)).
const browseTvEntry =
  /\{href:"\/discover\/tv",(messagesKey:"browsetv"|content:([\w$]+)\.formatMessage\(([\w$.]+)\.browsetv\)),(.*?)activeRegExp:\/\^\\\/discover\\\/tv\$\/\}/g;

function patchMenu(src) {
  if (!src.includes('href:"/discover/tv"')) return [src, 0];
  src = src.replace(
    /("components\.Layout\.Sidebar",\{[^}]*?browsetv:"Series",)/,
    '$1animes:"Animes",'
  );
  let n = 0;
  src = src.replace(browseTvEntry, (m, key, intl, msgs, rest) => {
    n++;
    const label = key.startsWith('messagesKey')
      ? 'messagesKey:"animes"'
      : `content:${intl}.formatMessage(${msgs}.animes)`;
    const series = m.replace(/activeRegExp:/, `activeMatch:${MATCH.series},activeRegExp:`);
    return `${series},{href:${ANIMES_HREF},${label},${rest}activeMatch:${MATCH.animes},activeRegExp:/^\\/discover\\/tv/}`;
  });
  if (!n) return [src, 0];
  // Let entries with activeMatch decide from the full URL.
  src = src.replace(
    /([\w$]+)\.pathname\.match\(([\w$]+)\.activeRegExp\)/g,
    '($2.activeMatch?$2.activeMatch($1.asPath||""):$1.pathname.match($2.activeRegExp))'
  );
  return [src, n];
}

// --------------------------------------------------- discover page switch ---

const BTN = 'whitespace-nowrap border px-3 py-2 text-sm font-medium leading-5 text-white transition';
const ON = 'border-indigo-500 bg-gradient-to-br from-indigo-600 to-purple-600 hover:from-indigo-500 hover:to-purple-500';
const OFF = 'border-gray-500 bg-gray-800 hover:bg-gray-700';

// Evaluated when clicked: the first day of the month, 6 months ago.
const SIX_MONTHS =
  '(function(){var d=new Date();d.setDate(1);d.setMonth(d.getMonth()-6);return d.toISOString().slice(0,10)})()';
const trendsHref = (base, dateParam, extra = '') =>
  `"${base}?${extra}sortBy=popularity.desc&${dateParam}="+${SIX_MONTHS}`;

// Movies and Series discover pages. Each gets a "Tous / 🔥 Tendances" switch.
// On the Series page, the anime keyword switches to the Animes variant.
const PAGES = [
  {
    marker: '"components.Discover.DiscoverMovies",{discovermovies',
    msg: 'discovermovies',
    dateParam: 'primaryReleaseDateGte',
    variants: (isAnime) => [
      { when: 'true', all: '"/discover/movies"', trends: trendsHref('/discover/movies', 'primaryReleaseDateGte'), trendsTitle: 'Tendances films' },
    ],
  },
  {
    marker: '"components.Discover.DiscoverTv",{discovertv',
    msg: 'discovertv',
    dateParam: 'firstAirDateGte',
    variants: (isAnime) => [
      { when: isAnime, all: ANIMES_HREF, trends: trendsHref('/discover/tv', 'firstAirDateGte', `keywords=${KW}&`), title: 'Animes', trendsTitle: 'Tendances animes' },
      // Series trends leave animes out: they have their own trends.
      { when: 'true', all: '"/discover/tv"', trends: trendsHref('/discover/tv', 'firstAirDateGte', `excludeKeywords=${KW}&`), trendsTitle: 'Tendances séries' },
    ],
  },
];

function patchDiscoverPage(src, page) {
  const start = src.indexOf(page.marker);
  if (start < 0) return [src, 0];
  const titleRe = new RegExp(`let ([\\w$]+)=([\\w$]+)\\.formatMessage\\(([\\w$]+)\\.${page.msg}\\);`, 'g');
  titleRe.lastIndex = start;
  const title = titleRe.exec(src);
  if (!title) return [src, 0];
  const routers = [...src.slice(start, title.index).matchAll(/([\w$]+)=\(0,[\w$]+\.useRouter\)\(\)/g)];
  if (!routers.length) return [src, 0];
  const R = routers[routers.length - 1][1];
  const toolbarRe = /\(0,([\w$]+)\.jsxs\)\("div",\{className:"mt-2 flex flex-grow flex-col sm:flex-row lg:flex-grow-0",children:\[/g;
  toolbarRe.lastIndex = title.index;
  const toolbar = toolbarRe.exec(src);
  if (!toolbar || toolbar.index - title.index > 2000) return [src, 0];
  const J = toolbar[1];

  const isAnime = `/(^|,)${KW}(,|$)/.test(String(${R}.query.keywords||""))`;
  // "Trends" = a release date floor sorted by popularity (the "Upcoming"
  // links also set a date floor, but without that sort).
  const isTrends = `(!!${R}.query.${page.dateParam}&&${R}.query.sortBy==="popularity.desc")`;
  const [, P, intl, msgs] = title;
  const original = `${intl}.formatMessage(${msgs}.${page.msg})`;

  // Nested ternaries over the variants (first match wins).
  const pick = (fn) => page.variants(isAnime).reduceRight((acc, v) => `(${v.when}?${fn(v)}:${acc})`, 'null');
  const newTitle = `let ${P}=${pick((v) => `(${isTrends}?"${v.trendsTitle}":${v.title ? `"${v.title}"` : original})`)};`;

  const button = (text, href, active, side) =>
    `(0,${J}.jsx)("button",{type:"button",onClick:()=>${R}.push(${href}),` +
    `className:"${BTN} ${side} "+(${active}?"${ON}":"${OFF}"),children:"${text}"})`;
  const switcher =
    `(0,${J}.jsxs)("div",{className:"mb-2 flex flex-grow sm:mb-0 sm:mr-2 lg:flex-grow-0",children:[` +
    button('Tous', pick((v) => v.all), `!${isTrends}`, 'flex-1 rounded-l-md border-r-0') + ',' +
    button('🔥 Tendances', pick((v) => v.trends), isTrends, 'flex-1 rounded-r-md') +
    ']}),';

  const insertAt = toolbar.index + toolbar[0].length;
  src =
    src.slice(0, title.index) + newTitle +
    src.slice(title.index + title[0].length, insertAt) + switcher + src.slice(insertAt);
  return [src, 1];
}

// ------------------------------------------------------------------- run ---

let patched = 0;
for (const file of walk(ROOT)) {
  let src = fs.readFileSync(file, 'utf8');
  if (src.startsWith(MARK)) continue;
  if (/^\/\*animes-menu-v\d+\*\//.test(src)) {
    console.warn(`[animes-menu] ${file} has an older patch; recreate the container to reset it`);
    continue;
  }
  if (!src.includes('/discover/')) continue;
  let [out, menus] = patchMenu(src);
  let pages = 0;
  for (const page of PAGES) {
    const [next, n] = patchDiscoverPage(out, page);
    out = next;
    pages += n;
  }
  if (menus || pages) {
    fs.writeFileSync(file, MARK + out);
    patched++;
    console.log(`[animes-menu] patched ${path.relative(ROOT, file)} (${menus} menu(s), ${pages} page(s))`);
  }
}
console.log(
  patched
    ? `[animes-menu] ${patched} file(s) patched`
    : '[animes-menu] nothing to patch (already patched or Seerr code changed)'
);
