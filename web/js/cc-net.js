/* Aba 4 · Rede, Pi-hole & NetTools */
(function () {
  'use strict';
  const { h, num, fmt, dash } = CC;

  CC.registerTab('net', 'Rede', {
    build(root) {
      // ---- Pi-hole
      this.ph = { badge: h('span'), stats: h('div'), tail: h('div', { class: 'list' }), pause: null };
      this.ph.pause = h('button', { class: 'btn', type: 'button', onclick: (e) => togglePause(e.currentTarget) }, '⏸ Pausar 5 min');
      const hole = h('div', { class: 'card s6' }, h('div', { class: 'ch' }, h('h2', { text: 'Pi-hole · DNS' }), h('div', { class: 'sp' }), this.ph.badge),
        this.ph.stats, h('div', { class: 'row', style: { margin: '12px 0' } }, this.ph.pause),
        h('div', { class: 'sub', style: { marginBottom: '6px' }, text: 'Bloqueados agora (ao vivo)' }), this.ph.tail);

      // ---- jogos
      this.games = h('div'); this.gbtn = h('button', { class: 'btn primary', type: 'button', onclick: (e) => testGames(e.currentTarget, this.games) }, '⚡ Testar latência');
      const gcard = h('div', { class: 'card s6' }, h('div', { class: 'ch' }, h('h2', { text: 'Termômetro de ping · Jogos' }), h('div', { class: 'sp' }), this.gbtn),
        this.games, h('div', { class: 'sub', style: { marginTop: '8px' }, text: 'Latência TCP real da Pi até o serviço de cada jogo (não é o ping da partida).' }));
      this.games.append(CC.empty('Toque em "Testar latência"'));

      // ---- nettools
      this.tool = h('select', { class: 'field', 'aria-label': 'Ferramenta' }, ...['ping', 'traceroute', 'whois', 'nslookup', 'portas'].map((t) => h('option', { value: t, text: t })));
      this.target = h('input', { class: 'field', placeholder: 'IP ou domínio (ex.: 8.8.8.8, steampowered.com)', autocapitalize: 'off', spellcheck: 'false', maxlength: 253 });
      this.ports = h('input', { class: 'field', placeholder: 'portas (22,80,443)', style: { maxWidth: '170px', minWidth: '120px', flex: 'none', display: 'none' }, maxlength: 60 });
      this.tool.addEventListener('change', () => { this.ports.style.display = this.tool.value === 'portas' ? '' : 'none'; });
      this.out = h('div', { class: 'pre', style: { display: 'none', marginTop: '12px' } });
      this.runBtn = h('button', { class: 'btn primary', type: 'button', onclick: (e) => runTool(e.currentTarget, this) }, '▶ Executar na Pi');
      this.target.addEventListener('keydown', (e) => { if (e.key === 'Enter') this.runBtn.click(); });
      const scanOut = h('div', { class: 'pre', style: { display: 'none', marginTop: '12px' } });
      const tools = h('div', { class: 'card s12' }, h('div', { class: 'ch' }, h('h2', { text: 'NetTools · diagnóstico a partir da Raspberry Pi' })),
        h('div', { class: 'row' }, this.tool, this.target, this.ports, this.runBtn,
          h('button', { class: 'btn', type: 'button', onclick: (e) => scan(e.currentTarget, scanOut) }, '📡 Varrer rede local')),
        this.out, scanOut);
      root.append(h('div', { class: 'grid' }, hole, gcard, tools));
    },

    renderHole(s, tail) {
      const ph = this.ph; CC.clear(ph.stats);
      const nb = CC.badge(s ? s.estado : 'OFFLINE'); ph.badge.replaceWith(nb); ph.badge = nb;
      const ok = s && s.estado === 'ONLINE';
      ph.pause.disabled = !ok;
      if (!ok) { ph.stats.append(CC.empty(s ? s.estado : 'SEM RESPOSTA', s && s.motivo)); }
      else {
        const paused = s.bloqueio === 'disabled';
        ph.pause.textContent = paused ? '▶ Retomar bloqueio' : '⏸ Pausar 5 min'; ph.pause.dataset.paused = paused ? '1' : '';
        ph.stats.append(h('div', { class: 'row', style: { justifyContent: 'space-between' } },
          h('div', {}, h('div', { class: 'big', text: String(s.bloqueadas ?? dash) }), h('div', { class: 'sub', text: `bloqueios · ${s.janela}` })),
          h('div', { style: { textAlign: 'right' } }, h('div', { class: 'big', text: num(s.percent_bloqueado, 1) + '%' }), h('div', { class: 'sub', text: `de ${s.consultas ?? dash} consultas` }))),
          h('div', { class: 'sub', style: { marginTop: '8px' }, text: paused ? `⚠ BLOQUEIO PAUSADO${s.pausa_restante_s ? ' · volta em ' + fmt.dur(s.pausa_restante_s) : ''}` : `Lista: ${s.dominios_na_lista ?? dash} domínios · ${s.clientes_ativos ?? dash} clientes ativos` }));
      }
      CC.clear(ph.tail);
      const items = (tail && tail.itens) || [];
      if (!items.length) ph.tail.append(h('div', { class: 'sub', text: ok ? 'nenhum bloqueio recente' : dash }));
      for (const i of items.slice(0, 12)) ph.tail.append(h('div', { class: 'li mono' }, h('span', { class: 'sub', text: fmt.clock(i.ts) }), h('span', { class: 'grow', text: i.dominio }), h('span', { class: 'sub', text: i.tipo || '' })));
    },
  });

  async function togglePause(btn) {
    const paused = btn.dataset.paused === '1';
    await CC.act(btn, () => CC.post(paused ? '/api/pihole/resume' : '/api/pihole/pause'));
    CC.tick(true);
  }

  async function testGames(btn, box) {
    btn.classList.add('busy'); CC.clear(box); box.append(CC.empty('Medindo…'));
    const r = await CC.get('/api/nettools/games', { timeout: 30000 });
    btn.classList.remove('busy'); CC.clear(box);
    if (!r.ok) { box.append(CC.empty('Falhou', CC.err(r))); return; }
    for (const g of r.data.itens) {
      const lvl = !g.disponivel ? 'bad' : g.ms < 60 ? '' : g.ms < 120 ? 'warn' : 'bad';
      const b = CC.bar(); b.set(g.disponivel ? Math.min(100, g.ms / 2) : 100, lvl || '');
      box.append(h('div', { class: 'game' }, h('b', { text: g.nome }), b,
        h('span', { class: 'mono', text: g.disponivel ? `${g.ms.toFixed(0)} ms` + (g.perda ? ` · ${g.perda}% perda` : '') : 'SEM RESPOSTA' })));
    }
  }

  async function runTool(btn, t) {
    const body = { ferramenta: t.tool.value, alvo: t.target.value.trim() };
    if (!body.alvo) { CC.toast('Informe um IP ou domínio', 'bad'); return; }
    if (body.ferramenta === 'portas') body.portas = t.ports.value.trim() || '22,80,443';
    t.out.style.display = ''; t.out.className = 'pre'; t.out.textContent = `$ ${body.ferramenta} ${body.alvo}…`;
    btn.classList.add('busy');
    const r = await CC.post('/api/nettools/run', body, { timeout: 60000 });
    btn.classList.remove('busy');
    const d = r.data || {};
    t.out.className = 'pre ' + (d.ok ? 'ok' : 'err');
    t.out.textContent = d.saida || d.erro || 'sem saída';
    if (d.instalar) t.out.textContent += `\n\n(instale na Pi:  ${d.instalar})`;
  }

  async function scan(btn, out) {
    out.style.display = ''; out.className = 'pre'; out.textContent = 'varrendo a sub-rede… (até ~30 s)';
    btn.classList.add('busy');
    const r = await CC.post('/api/nettools/scan', {}, { timeout: 90000 });
    btn.classList.remove('busy');
    const d = r.data || {};
    if (!d.ok) { out.className = 'pre err'; out.textContent = d.erro || CC.err(r); return; }
    out.className = 'pre ok';
    out.textContent = `${d.rede} · ${d.hosts.length} ativos de ${d.analisados} (${d.segundos}s)\n` + d.hosts.map((x) => `${x.ip.padEnd(16)} ${x.mac || '—'}`).join('\n');
  }

  CC.poll('hole', async () => {
    const [s, t] = await Promise.all([CC.get('/api/pihole/status'), CC.get('/api/pihole/tail')]);
    CC.tabs.net.renderHole(s.ok ? s.data : null, t.ok ? t.data : null);
  }, 4000, ['net']);
})();
