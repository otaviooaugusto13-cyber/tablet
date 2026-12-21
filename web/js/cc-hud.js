/* Aba 1 · HUD / Visão Geral */
(function () {
  'use strict';
  const { h, num, fmt, dash } = CC;
  CC.data = { devices: null };            // cache compartilhado entre abas

  const lvl = (v, w, c) => (typeof v !== 'number' ? '' : v >= c ? 'bad' : v >= w ? 'warn' : '');

  CC.registerTab('hud', 'HUD', {
    build(root) {
      // ---- Pi
      const g = { cpu: CC.ring('CPU'), ram: CC.ring('RAM'), sd: CC.ring('microSD'), tmp: CC.ring('Temp') };
      const info = h('dl', { class: 'kv', style: { marginTop: '12px' } });
      const chips = h('div', { class: 'chips' });
      const piBadge = h('span');
      this.pi = { g, info, chips, piBadge };
      const piCard = h('div', { class: 'card s7' },
        h('div', { class: 'ch' }, h('h2', { text: 'Raspberry Pi 3 · Núcleo' }), h('div', { class: 'sp' }), piBadge),
        h('div', { class: 'gauges' }, g.cpu, g.ram, g.sd, g.tmp), chips, info);

      // ---- protocolos
      const steps = h('div', { class: 'steps' });
      const pb = (id, title, sub, cls, confirm) => h('button', { class: 'btn ' + cls, type: 'button', onclick: (e) => runProto(e.currentTarget, id, confirm, steps) }, h('span', {}, title, h('small', { text: sub })));
      const protoCard = h('div', { class: 'card s5' }, h('div', { class: 'ch' }, h('h2', { text: 'Protocolos' })),
        h('div', { class: 'proto' },
          pb('trabalho', 'Protocolo Trabalho', 'liga o PC · acorda o tablet · acende as luzes', 'primary'),
          pb('bancada', 'Protocolo Bancada 3D', 'abre o status da impressora', ''),
          pb('boa-noite', 'Protocolo Boa Noite', 'desliga o PC (confirma) · apaga luzes · apaga o tablet', 'danger',
            { title: 'Boa Noite', text: 'Isto vai DESLIGAR o PC, apagar as luzes e apagar a tela do tablet. Continuar?', label: 'Desligar tudo', danger: true })),
        steps);

      // ---- PC
      this.pc = { body: h('div'), badge: h('span') };
      const pcCard = h('div', { class: 'card s7' }, h('div', { class: 'ch' }, h('h2', { text: 'Desktop PC · RTX 3060' }), h('div', { class: 'sp' }), this.pc.badge), this.pc.body);

      // ---- resumos
      this.q = { hole: h('div', { class: 'big', text: dash }), holeSub: h('div', { class: 'sub' }), print: h('div', { class: 'big', text: dash }), printBar: CC.bar(), printSub: h('div', { class: 'sub' }), radar: h('div', { class: 'big', text: dash }), radarSub: h('div', { class: 'sub' }) };
      const tile = (title, tab, ...kids) => h('div', { class: 'card tile', onclick: () => CC.show(tab) }, h('div', { class: 'ch' }, h('h2', { text: title })), ...kids);
      const tiles = h('div', { class: 's5' }, h('div', { class: 'tiles', style: { gridTemplateColumns: '1fr' } },
        tile('Pi-hole', 'net', this.q.hole, this.q.holeSub),
        tile('Neptune 3', 'printer', this.q.print, h('div', { style: { margin: '8px 0' } }, this.q.printBar), this.q.printSub),
        tile('Radar de segurança', 'sec', this.q.radar, this.q.radarSub)));

      // ---- presença (destaque)
      const el = this.pres = { estado: h('div', { class: 'pres-state', text: dash }), sub: h('div', { class: 'sub' }), steps: h('div', { class: 'steps' }) };
      const bt = (text, path, ask) => h('button', { class: 'btn', type: 'button', text, onclick: async (e) => {
        const b = e.currentTarget;
        if (ask && !(await CC.confirm(ask))) return;
        await CC.act(b, () => CC.post('/api/presence/' + path), text + ': enviado');
        loadPresence();
      } });
      const presCard = h('div', { class: 'card s12 pres' }, h('div', { class: 'ch' }, h('h2', { text: 'Presença' })), el.estado, el.sub, el.steps,
        h('div', { class: 'row' }, bt('Saí (forçar ausente)', 'away'),
          bt('Testar chegada', 'test', { title: 'Testar chegada', text: 'Executa o protocolo real: liga o PC, a tela e as luzes e chama a Alexa.', label: 'Executar' }),
          bt('Reset', 'reset')));
      root.append(h('div', { class: 'grid' }, presCard, piCard, protoCard, pcCard, tiles));
      this.renderPC(null);
    },

    renderPi(d) {
      const { g, info, chips, piBadge } = this.pi;
      clearEl(info); clearEl(chips);
      if (!d) {
        for (const k in g) g[k].set(0, dash);
        const off = CC.badge('OFFLINE'); piBadge.replaceWith(off); this.pi.piBadge = off;
        chips.append(CC.empty('Pi sem resposta', 'verifique o link com a Pi')); return;
      }
      const ram = d.ram || {}, sd = d.disco || {};
      g.cpu.set(d.cpu_percent, num(d.cpu_percent, 0) + '%', lvl(d.cpu_percent, 70, 90));
      g.ram.set(ram.percent, num(ram.percent, 0) + '%', lvl(ram.percent, 75, 90));
      g.sd.set(sd.percent, num(sd.percent, 0) + '%', lvl(sd.percent, 80, 92));
      g.tmp.set(typeof d.temp_c === 'number' ? Math.min(100, d.temp_c / 85 * 100) : 0, typeof d.temp_c === 'number' ? d.temp_c.toFixed(0) + '°' : dash, lvl(d.temp_c, 70, 80));
      const pw = d.energia || {};
      const crit = (d.alertas || []).some((a) => a.nivel === 'crit'), warn = (d.alertas || []).length > 0;
      const nb = CC.badge(crit ? 'OFFLINE' : 'ONLINE'); nb.textContent = crit ? 'ATENÇÃO' : warn ? 'ONLINE · AVISO' : 'NOMINAL';
      this.pi.piBadge.replaceWith(nb); this.pi.piBadge = nb;
      for (const a of d.alertas || []) chips.append(h('span', { class: 'chip ' + a.nivel, text: (a.nivel === 'crit' ? '⚠ ' : '') + a.msg }));
      if (!pw.disponivel) chips.append(h('span', { class: 'chip', text: 'Tensão: vcgencmd indisponível' }));
      else if (!(d.alertas || []).length) chips.append(h('span', { class: 'chip ok', text: 'Fonte e temperatura OK' }));
      const kv = (k, v) => info.append(h('dt', { text: k }), h('dd', { class: 'mono', text: v }));
      kv('Uptime', fmt.dur(d.uptime_s));
      kv('RAM', ram.total_mb ? `${ram.usada_mb} / ${ram.total_mb} MB` + (ram.swap_usada_mb ? ` · swap ${ram.swap_usada_mb} MB` : '') : dash);
      kv('microSD', sd.total_gb ? `${sd.usado_gb} / ${sd.total_gb} GB` : dash);
      kv('Load 1/5/15', d.load ? d.load.join(' · ') : dash);
      kv('Energia (get_throttled)', pw.disponivel ? pw.raw : 'indisponível');
      kv('Backend Flask (RSS)', d.processo_rss_mb != null ? d.processo_rss_mb + ' MB' : dash);
      kv('Endereços', (d.ips || []).map((i) => i.ip).join(' · ') || dash);
    },

    renderPC(t) {
      const { body, badge } = this.pc; clearEl(body);
      const standby = !t || !t.online;
      const st = !t ? 'OFFLINE' : t.estado;
      const nb = CC.waiting(t && t.estado) ? CC.badge(t.estado) : CC.badge(standby ? 'STANDBY' : 'ONLINE');
      badge.replaceWith(nb); this.pc.badge = nb;
      if (standby) {
        const why = !t ? 'sem resposta da Pi' : t.recebido ? `sem telemetria há ${fmt.dur(t.idade_s)}` : (t.motivo || 'nenhuma telemetria recebida');
        body.append(h('div', { class: 'standby' }, h('div', { class: 'big', text: CC.waiting(st) ? 'AGUARDANDO' : 'STANDBY' }),
          h('div', { class: 'col', style: { flex: 1 } }, h('div', { class: 'sub', text: why }),
            h('div', { class: 'row' }, h('button', { class: 'btn primary', type: 'button', onclick: (e) => CC.act(e.currentTarget, () => CC.post('/api/pc/wake'), 'Wake-on-LAN enviado') }, '⏻ Ligar PC')))));
        return;
      }
      const d = t.dados, gpu = d.gpu || {}, cpu = d.cpu || {}, ram = d.ram || {}, net = d.rede || {};
      const m = (n, pct, val, extra) => { const b = CC.bar(); b.set(pct, lvl(pct, 75, 92)); return h('div', { class: 'metric' }, h('span', { class: 'n', text: n }), b, h('span', { class: 'v', text: val })); };
      body.append(
        m('CPU', cpu.percent, num(cpu.percent, 0) + '% · ' + (cpu.temp_c != null ? cpu.temp_c.toFixed(0) + '°C' : 'temp —')),
        m('GPU', gpu.percent, gpu.nome ? num(gpu.percent, 0) + '% · ' + (gpu.temp_c != null ? gpu.temp_c.toFixed(0) + '°C' : 'temp —') : 'sem GPU NVIDIA'),
        m('VRAM', gpu.vram_total_mb ? gpu.vram_usada_mb / gpu.vram_total_mb * 100 : null, gpu.vram_total_mb ? `${(gpu.vram_usada_mb / 1024).toFixed(1)}/${(gpu.vram_total_mb / 1024).toFixed(0)} GB` : dash),
        m('RAM', ram.percent, ram.total_gb ? `${num(ram.usada_gb, 1)}/${num(ram.total_gb, 0)} GB` : dash),
        h('div', { class: 'row', style: { justifyContent: 'space-between', marginTop: '10px' } },
          h('span', { class: 'mono sub', text: `▼ ${fmt.bps(net.rx_bps)}   ▲ ${fmt.bps(net.tx_bps)}` }),
          h('span', { class: 'sub', text: `${d.host || 'PC'} · ligado há ${fmt.dur(d.uptime_s)}` })));
    },
  });

  function clearEl(el) { return CC.clear(el); }

  async function runProto(btn, id, confirm, stepsEl) {
    if (confirm && !(await CC.confirm(confirm))) return;
    const r = await CC.act(btn, () => CC.post('/api/protocolos/' + id, confirm ? { confirm: true } : {}, { timeout: 40000 }), 'protocolo executado');
    clearEl(stepsEl);
    for (const p of (r.data && r.data.passos) || []) stepsEl.append(h('div', { class: p.pulado ? 's' : p.ok ? '' : 'f', text: `${p.passo}: ${p.detalhe || (p.ok ? 'ok' : 'falhou')}` }));
    if (id === 'bancada') CC.show('printer');
  }

  // ---------------------------------------------------------------- polling
  const T = CC.tabs.hud;
  CC.poll('pi', async () => { const r = await CC.get('/api/pi/status'); T.renderPi(r.ok ? r.data : null); }, 3000, ['hud']);
  const GAT = { wifi_connect: 'Wi-Fi conectou', wifi_disconnect: 'Wi-Fi desconectou', door_open: 'porta abriu', timeout: 'tempo limite', manual: 'ação manual' };
  async function loadPresence() {
    const r = await CC.get('/api/presence/status'), el = T.pres;
    const d = r.ok ? r.data : null;
    clearEl(el.steps);
    el.estado.textContent = d ? { EM_CASA: 'Em casa', AUSENTE: 'Ausente', AGUARDANDO_PORTA: 'Aguardando a porta' }[d.estado] : 'Sem resposta';
    if (!d) { el.sub.textContent = 'A Pi não respondeu.'; return; }
    const ev = d.ultimo_evento, line = (cls, text) => el.steps.append(h('div', { class: cls, text }));
    el.sub.textContent = `Mudou às ${fmt.clock(d.desde)}${d.gatilho ? ' por ' + GAT[d.gatilho] : ''}. ` +
      (ev ? `Último gatilho: ${GAT[ev.trigger]} às ${fmt.clock(ev.ts)}.` : 'Nenhum gatilho recebido.');
    line(d.alexa_configurada ? '' : 's', 'Voice Monkey: ' + (d.alexa_configurada ? 'configurado' : 'Não configurado (a frase só vai para o log)'));
    line('s', `Sensor de porta: ${d.use_door_sensor ? 'ativado' : 'Não configurado'} · Ping do celular: ${d.ping_configurado ? (d.visto_em ? 'visto às ' + fmt.clock(d.visto_em) : 'sem leitura') : 'Não configurado'}`);
    const c = d.chegada;
    if (c) {
      line('', `Última chegada às ${fmt.clock(c.ts)}: ${c.status}`);
      for (const p of c.etapas) line(p.pulado ? 's' : p.ok ? '' : 'f', `${p.passo}: ${p.pulado ? 'Não configurado' : p.detalhe || (p.ok ? 'ok' : 'falhou')}`);
    }
  }
  CC.poll('presence', loadPresence, 10000, ['hud']);
  CC.poll('pc', async () => { const r = await CC.get('/api/pc/telemetry'); T.renderPC(r.ok ? r.data : null); }, 3000, ['hud']);
  CC.poll('devices', async () => {
    const r = await CC.get('/api/devices/status');
    CC.data.devices = r.ok ? r.data : null;
    const air = r.ok && r.data.obs && r.data.obs.no_ar === true;
    document.getElementById('b-air').classList.toggle('show', !!air);
    if (CC.tabs.devices && CC.tabs.devices.built && CC.current === 'devices') CC.tabs.devices.renderDevices();
  }, 6000);
  CC.poll('hud-quick', async () => {
    const [a, b] = await Promise.all([CC.get('/api/pihole/status'), CC.get('/api/octoprint/status')]);
    const q = T.q, ph = a.data || {}, pr = b.data || {};
    q.hole.textContent = ph.estado === 'ONLINE' ? `${num(ph.percent_bloqueado, 1)}%` : (ph.estado || dash);
    q.holeSub.textContent = ph.estado === 'ONLINE' ? `${ph.bloqueadas ?? dash} bloqueios · bloqueio ${ph.bloqueio === 'enabled' ? 'ativo' : ph.bloqueio === 'disabled' ? 'PAUSADO' : dash}` : (ph.motivo || '');
    const on = pr.estado === 'ONLINE';
    q.print.textContent = on ? (pr.imprimindo || pr.pausada ? `${num(pr.progresso, 0)}%` : pr.conectada ? 'LIVRE' : 'DESCONECTADA') : (pr.estado || dash);
    q.printBar.set(on && (pr.imprimindo || pr.pausada) ? pr.progresso : 0);
    q.printSub.textContent = on ? (pr.imprimindo ? `restam ${fmt.dur(pr.restante_s)}` : (pr.octoprint_estado || '')) : (pr.motivo || '');
  }, 10000, ['hud']);
})();
