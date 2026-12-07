// JG Concursos - service worker (funciona offline depois da primeira visita)
const V = 'bjv-v153';
const SHELL = ['./', 'index.html', 'app.html', 'manifest.webmanifest', 'icons/icon-192.png?v=4', 'icons/icon-512.png?v=4'];

self.addEventListener('install', e => {
  e.waitUntil(caches.open(V).then(c => Promise.all(SHELL.map(u => c.add(new Request(u, { cache: 'reload' }))))).then(() => self.skipWaiting()));
});
self.addEventListener('activate', e => {
  e.waitUntil(caches.keys().then(ks => Promise.all(ks.filter(k => k !== V).map(k => caches.delete(k)))).then(() => self.clients.claim()));
});
self.addEventListener('fetch', e => {
  const req = e.request;
  if (req.method !== 'GET') return;
  const url = new URL(req.url);
  const mesmaOrigem = url.origin === location.origin;
  const fonte = /fonts\.(googleapis|gstatic)\.com$/.test(url.hostname);
  if (mesmaOrigem && /venda\.html$/.test(url.pathname)) return;   // página de venda: sempre direto da rede
  if (!mesmaOrigem && !fonte) return;            // leis.json do GitHub etc. vão direto à rede
  if (mesmaOrigem && (req.mode === 'navigate' || /(app|index)\.html$/.test(url.pathname))) {
    // páginas do app: rede primeiro (304 barato se nada mudou); sem rede, usa a cópia guardada
    e.respondWith(
      caches.open(V).then(async c => {
        try {
          const r = await fetch(req, { cache: 'no-cache' });
          if (r && r.ok) c.put(req, r.clone());
          return r;
        } catch (_) {
          const hit = await c.match(req, { ignoreSearch: true });
          return hit || c.match(url.pathname.endsWith('app.html') ? 'app.html' : 'index.html');
        }
      })
    );
    return;
  }
  e.respondWith(
    caches.open(V).then(async c => {
      const hit = await c.match(req, { ignoreSearch: true });
      // revalida em segundo plano (304 barato se nada mudou)
      const net = fetch(req, { cache: 'no-cache' }).then(r => { if (r && r.ok) c.put(req, r.clone()); return r; }).catch(() => null);
      if (hit) { e.waitUntil(net); return hit; }
      const r = await net;
      return r || (req.mode === 'navigate' ? c.match(url.pathname.endsWith('app.html') ? 'app.html' : 'index.html') : Response.error());
    })
  );
});
