from __future__ import annotations

UI_HTML = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <meta name="color-scheme" content="dark light">
  <base href="__INGRESS_BASE__">
  <title>Local Torrent Stream Gateway</title>
  <link rel="stylesheet" href="ui/app.css">
</head>
<body>
  <main class="shell">
    <header>
      <div>
        <p class="eyebrow">HOME ASSISTANT</p>
        <h1>Torrent Gateway</h1>
        <p class="subtitle">Local, seekable streaming at a glance.</p>
      </div>
      <div class="header-actions">
        <span id="health" class="badge"><i></i> Connecting</span>
        <button id="refresh" class="icon-button" aria-label="Refresh" title="Refresh">↻</button>
      </div>
    </header>

    <section class="metrics" aria-label="Gateway summary">
      <article><span>Active torrents</span><strong id="torrent-count">—</strong><small id="torrent-limit">Loading</small></article>
      <article><span>Download</span><strong id="download-rate">—</strong><small>Combined transfer rate</small></article>
      <article><span>Upload</span><strong id="upload-rate">—</strong><small>Combined transfer rate</small></article>
      <article class="storage"><span>Cache storage</span><strong id="cache-used">—</strong><small id="cache-limit">Loading</small><div class="meter"><b id="cache-meter"></b></div></article>
    </section>

    <section class="panel add-panel">
      <div class="section-heading">
        <div><p class="eyebrow">NEW DOWNLOAD</p><h2>Add a torrent</h2></div>
      </div>
      <form id="add-form">
        <label><span>Source type</span><select id="source-type"><option value="magnet">Magnet link</option><option value="infoHash">Info hash</option><option value="torrentUrl">Torrent URL</option></select></label>
        <label class="source"><span>Source</span><input id="source" required autocomplete="off" placeholder="magnet:?xt=urn:btih:…"></label>
        <button class="primary" type="submit">Add torrent</button>
      </form>
      <p id="form-message" class="message" role="status"></p>
    </section>

    <section class="panel integration-panel">
      <div class="section-heading">
        <div><p class="eyebrow">STREMIO</p><h2>Create manifest</h2></div>
      </div>
      <p class="section-copy">Generate the private manifest URL for this gateway. Use an HTTPS address that Stremio can reach.</p>
      <div class="manifest-builder">
        <label><span>Public gateway URL</span><input id="gateway-url" type="url" autocomplete="url" placeholder="https://torrent.example.com"></label>
        <button id="generate-manifest" class="primary">Create manifest</button>
      </div>
      <div id="manifest-result" class="manifest-result" hidden>
        <label><span>Manifest URL</span><input id="manifest-url" readonly></label>
        <div class="manifest-actions"><button id="copy-manifest" class="secondary">Copy URL</button><a id="install-stremio" class="primary link-button">Open in Stremio</a></div>
      </div>
      <p id="manifest-message" class="message" role="status"></p>
    </section>

    <section class="panel settings-panel">
      <div class="section-heading">
        <div><p class="eyebrow">STORAGE</p><h2>Cache &amp; cleanup</h2></div>
      </div>
      <p class="section-copy">Cleanup runs every 15 minutes. It removes expired or least-recently-played torrents, but never one that is actively streaming.</p>
      <form id="settings-form">
        <label><span>Maximum cache (GB)</span><input id="max-cache-gb" type="number" min="1" step="1" required></label>
        <label><span>Keep inactive torrents (hours)</span><input id="cleanup-hours" type="number" min="1" step="1" required></label>
        <button class="primary" type="submit">Save settings</button>
      </form>
      <p id="settings-message" class="message" role="status"></p>
    </section>

    <section class="panel">
      <div class="section-heading">
        <div><p class="eyebrow">LIBTORRENT</p><h2>Torrents</h2></div>
        <button id="cleanup" class="secondary">Run cleanup</button>
      </div>
      <div id="torrent-list" class="torrent-list" aria-live="polite"></div>
    </section>

    <footer><span id="version">Gateway</span><span>Data refreshes every 5 seconds</span></footer>
  </main>
  <script src="ui/app.js" defer></script>
</body>
</html>
"""

UI_CSS = """
:root{--bg:#091015;--panel:#111b22;--line:#263740;--text:#f3f7f8;--muted:#8fa3ad;--accent:#67e8a5;--accent-2:#35b979;--danger:#ff7b7b;--shadow:0 18px 55px rgba(0,0,0,.25)}
*{box-sizing:border-box}body{margin:0;background:radial-gradient(circle at 80% -20%,#183d3d 0,transparent 35%),var(--bg);color:var(--text);font:15px/1.5 system-ui,-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;min-height:100vh}.shell{width:min(1180px,calc(100% - 32px));margin:auto;padding:42px 0 24px}header,.section-heading,.header-actions{display:flex;align-items:center;justify-content:space-between;gap:20px}h1,h2,p{margin:0}h1{font-size:clamp(30px,5vw,46px);letter-spacing:-.045em;line-height:1.05}h2{font-size:22px;letter-spacing:-.02em}.eyebrow{color:var(--accent);font-size:11px;font-weight:800;letter-spacing:.18em;margin-bottom:7px}.subtitle{color:var(--muted);margin-top:10px}.badge{display:inline-flex;align-items:center;gap:8px;background:var(--panel);border:1px solid var(--line);border-radius:999px;padding:8px 13px;color:var(--muted)}.badge i{width:8px;height:8px;border-radius:50%;background:#f6be4f}.badge.ok i{background:var(--accent);box-shadow:0 0 14px var(--accent)}button,input,select{font:inherit}button{cursor:pointer}.icon-button,.secondary,.primary,.danger{border-radius:10px;border:1px solid var(--line);color:var(--text);font-weight:700}.icon-button{width:42px;height:42px;background:var(--panel);font-size:22px}.metrics{display:grid;grid-template-columns:repeat(4,1fr);gap:14px;margin:32px 0 18px}.metrics article,.panel{background:linear-gradient(145deg,rgba(22,36,45,.98),rgba(15,25,31,.98));border:1px solid var(--line);box-shadow:var(--shadow)}.metrics article{padding:20px;border-radius:16px;min-height:132px;display:flex;flex-direction:column}.metrics span{color:var(--muted);font-size:13px}.metrics strong{font-size:28px;letter-spacing:-.035em;margin-top:9px}.metrics small{color:var(--muted);margin-top:auto}.meter{height:5px;background:#27343b;border-radius:99px;margin-top:9px;overflow:hidden}.meter b,.progress b{display:block;height:100%;width:0;background:linear-gradient(90deg,var(--accent-2),var(--accent));border-radius:inherit;transition:width .35s}.panel{padding:24px;border-radius:18px;margin-top:18px}.add-panel form{display:grid;grid-template-columns:180px 1fr auto;gap:12px;margin-top:20px;align-items:end}.settings-panel form{display:grid;grid-template-columns:1fr 1fr auto;gap:12px;margin-top:20px;align-items:end}label span{display:block;color:var(--muted);font-size:12px;font-weight:700;margin:0 0 7px 2px}input,select{width:100%;height:44px;border:1px solid var(--line);border-radius:10px;background:#0b1419;color:var(--text);padding:0 13px;outline:none}input:focus,select:focus{border-color:var(--accent-2);box-shadow:0 0 0 3px rgba(53,185,121,.15)}.primary,.secondary,.danger{height:44px;padding:0 18px}.primary{background:var(--accent);border-color:var(--accent);color:#062115}.secondary{background:#18262e}.danger{height:36px;background:transparent;color:var(--danger);border-color:#573637}.message{min-height:20px;color:var(--muted);margin-top:10px}.message.error{color:var(--danger)}.torrent-list{display:grid;gap:12px;margin-top:20px}.torrent{background:rgba(7,14,18,.55);border:1px solid var(--line);border-radius:14px;padding:18px}.torrent-top,.torrent-meta,.torrent-stats{display:flex;align-items:center;gap:14px}.torrent-top{justify-content:space-between}.torrent-name{font-weight:750;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.torrent-status{text-transform:capitalize;color:var(--accent);font-size:12px;margin-top:3px}.progress{height:7px;background:#25343b;border-radius:99px;overflow:hidden;margin:16px 0 12px}.torrent-meta{color:var(--muted);font-size:12px;justify-content:space-between}.torrent-stats{gap:18px}.torrent-stats span{white-space:nowrap}.empty{text-align:center;padding:52px 20px;color:var(--muted)}.empty strong{display:block;color:var(--text);font-size:18px;margin-bottom:5px}footer{display:flex;justify-content:space-between;color:var(--muted);font-size:12px;padding:20px 4px}.error-box{color:var(--danger);border:1px solid #573637;background:#261719;border-radius:12px;padding:16px}.section-copy{color:var(--muted);margin-top:8px}.manifest-builder{display:grid;grid-template-columns:1fr auto;gap:12px;align-items:end;margin-top:20px}.manifest-result{display:grid;grid-template-columns:1fr auto;gap:12px;align-items:end;margin-top:14px}.manifest-actions{display:flex;gap:8px}.link-button{display:inline-flex;align-items:center;text-decoration:none;border-radius:10px;font-weight:700;white-space:nowrap}
@media(max-width:850px){.metrics{grid-template-columns:repeat(2,1fr)}.add-panel form,.settings-panel form{grid-template-columns:1fr}.primary{width:100%}}
@media(max-width:650px){.manifest-builder,.manifest-result{grid-template-columns:1fr}.manifest-actions>*{flex:1;justify-content:center}.manifest-actions .primary{width:auto}}
@media(max-width:520px){.shell{width:min(100% - 20px,1180px);padding-top:24px}header{align-items:flex-start}.header-actions{gap:8px}.badge{font-size:12px}.metrics{gap:9px}.metrics article{padding:15px;min-height:120px}.metrics strong{font-size:22px}.panel{padding:17px}.torrent-meta{align-items:flex-start}.torrent-stats{display:grid;grid-template-columns:1fr 1fr;gap:3px 12px}footer{display:block}footer span{display:block;margin-top:4px}}
"""

UI_JS = r"""
const $=s=>document.querySelector(s);let busy=false;let manifestPath='';
const fmtBytes=n=>{if(!Number.isFinite(n))return '—';const u=['B','KB','MB','GB','TB'];let i=0;while(n>=1024&&i<u.length-1){n/=1024;i++}return `${n.toFixed(i?1:0)} ${u[i]}`};
const fmtRate=n=>`${fmtBytes(n)}/s`;
const esc=s=>String(s??'').replace(/[&<>'"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;',"'":'&#39;','"':'&quot;'}[c]));
async function request(path,options={}){const r=await fetch(path,{...options,headers:{'Content-Type':'application/json',...(options.headers||{})}});if(!r.ok){let msg=`Request failed (${r.status})`;try{msg=(await r.json()).detail||msg}catch{}throw new Error(msg)}return r.status===204?null:r.json()}
function render(data){
  const ts=data.torrents||[];const down=ts.reduce((n,t)=>n+(t.downloadRate||0),0);const up=ts.reduce((n,t)=>n+(t.uploadRate||0),0);
  $('#health').className='badge ok';$('#health').innerHTML='<i></i> Online';$('#torrent-count').textContent=ts.length;$('#torrent-limit').textContent=`Limit ${data.maxActiveTorrents}`;$('#download-rate').textContent=fmtRate(down);$('#upload-rate').textContent=fmtRate(up);$('#cache-used').textContent=fmtBytes(data.cacheBytes);$('#cache-limit').textContent=`of ${fmtBytes(data.cacheLimitBytes)}`;$('#cache-meter').style.width=`${Math.min(100,(data.cacheBytes/data.cacheLimitBytes)*100)||0}%`;$('#version').textContent=`Gateway ${data.version}`;
  $('#torrent-list').innerHTML=ts.length?ts.map(t=>{const p=Math.max(0,Math.min(100,(t.progress||0)*100));const name=t.name||t.selected_file||t.info_hash||t.id;return `<article class="torrent"><div class="torrent-top"><div style="min-width:0"><div class="torrent-name" title="${esc(name)}">${esc(name)}</div><div class="torrent-status">${esc(t.status)} · ${p.toFixed(1)}%</div></div><button class="danger" data-remove="${esc(t.id)}">Remove</button></div><div class="progress"><b style="width:${p}%"></b></div><div class="torrent-meta"><div class="torrent-stats"><span>↓ ${fmtRate(t.downloadRate)}</span><span>↑ ${fmtRate(t.uploadRate)}</span><span>${t.peers||0} peers</span><span>${t.seeds||0} seeds</span></div><span>${t.active_streams||0} active streams</span></div></article>`}).join(''):'<div class="empty"><strong>No active torrents</strong>Add a magnet link, info hash, or torrent URL above.</div>';
}
async function refresh(){if(busy)return;busy=true;try{render(await request('ui/api/status'))}catch(e){$('#health').className='badge';$('#health').innerHTML='<i></i> Offline';$('#torrent-list').innerHTML=`<div class="error-box">${esc(e.message)}</div>`}finally{busy=false}}
async function loadIntegration(){try{const data=await request('ui/api/integration');manifestPath=data.manifestPath;if(data.publicBaseUrl)$('#gateway-url').value=data.publicBaseUrl;if(data.manifestUrl)showManifest(data.manifestUrl)}catch(e){const m=$('#manifest-message');m.className='message error';m.textContent=e.message}}
async function loadSettings(){try{const data=await request('ui/api/settings');$('#max-cache-gb').value=data.maxCacheGb;$('#cleanup-hours').value=data.cleanupAfterHours}catch(e){const m=$('#settings-message');m.className='message error';m.textContent=e.message}}
function showManifest(url){$('#manifest-url').value=url;$('#install-stremio').href=url.replace(/^https?:\/\//,'stremio://');$('#manifest-result').hidden=false}
$('#generate-manifest').addEventListener('click',()=>{const m=$('#manifest-message');m.className='message';const base=$('#gateway-url').value.trim().replace(/\/$/,'');try{const parsed=new URL(base);if(!['http:','https:'].includes(parsed.protocol))throw new Error();if(parsed.protocol!=='https:'&&!['127.0.0.1','localhost'].includes(parsed.hostname)){m.className='message error';m.textContent='Stremio normally requires HTTPS for non-localhost add-ons.'}else m.textContent='Manifest ready.';showManifest(base+manifestPath)}catch{m.className='message error';m.textContent='Enter a valid HTTP or HTTPS gateway URL.'}});
$('#copy-manifest').addEventListener('click',async()=>{try{await navigator.clipboard.writeText($('#manifest-url').value);$('#manifest-message').textContent='Manifest URL copied.'}catch{$('#manifest-url').select();$('#manifest-message').textContent='Select and copy the manifest URL.'}});
$('#source-type').addEventListener('change',e=>{$('#source').placeholder={magnet:'magnet:?xt=urn:btih:…',infoHash:'40 or 64 character info hash',torrentUrl:'https://example.com/file.torrent'}[e.target.value]});
$('#add-form').addEventListener('submit',async e=>{e.preventDefault();const m=$('#form-message');m.className='message';m.textContent='Adding torrent…';try{await request('ui/api/torrents',{method:'POST',body:JSON.stringify({[$('#source-type').value]:$('#source').value.trim()})});$('#source').value='';m.textContent='Torrent added.';await refresh()}catch(err){m.className='message error';m.textContent=err.message}});
$('#settings-form').addEventListener('submit',async e=>{e.preventDefault();const m=$('#settings-message');const b=e.submitter;m.className='message';m.textContent='Saving settings…';b.disabled=true;try{const data=await request('ui/api/settings',{method:'PUT',body:JSON.stringify({max_cache_gb:Number($('#max-cache-gb').value),cleanup_after_hours:Number($('#cleanup-hours').value)})});m.textContent=data.removed.length?`Settings saved. Cleanup removed ${data.removed.length} torrent(s).`:'Settings saved. Nothing needed cleanup.';await refresh()}catch(err){m.className='message error';m.textContent=err.message}finally{b.disabled=false}});
$('#torrent-list').addEventListener('click',async e=>{const id=e.target.dataset.remove;if(!id||!confirm('Remove this torrent and its downloaded files?'))return;e.target.disabled=true;try{await request(`ui/api/torrents/${encodeURIComponent(id)}`,{method:'DELETE'});await refresh()}catch(err){alert(err.message);e.target.disabled=false}});
$('#cleanup').addEventListener('click',async()=>{const b=$('#cleanup');b.disabled=true;try{const r=await request('ui/api/cleanup',{method:'POST'});alert(r.removed.length?`Removed ${r.removed.length} torrent(s).`:'Nothing to clean up.');await refresh()}catch(e){alert(e.message)}finally{b.disabled=false}});
$('#refresh').addEventListener('click',refresh);refresh();loadIntegration();loadSettings();setInterval(refresh,5000);
"""
