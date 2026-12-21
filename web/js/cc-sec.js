/* Aba 7 · Segurança (Honeypot / Alerta Vermelho), Contatos VIP e Console de comando rápido (rodapé fixo) */
(function () {
  'use strict';
  const { h, fmt, dash } = CC;
  const KIND = { honeypot: 'ISCA', portscan: 'PORT SCAN' };

  CC.registerTab('sec', 'Segurança', {
    build(root) {
      this.hp = h('div', { class: 'sub' }); this.alerts = h('div', { class: 'list' }); this.badge = h('span');
      this.ackBtn = h('button', { class: 'btn danger sm', type: 'button', onclick: (e) => CC.act(e.currentTarget, () => CC.post('/api/security/alerts/ack', { id: 'all' }), 'alertas reconhecidos').then(poll) }, '✓ Reconhecer / limpar alertas');
      const radar = h('div', { class: 'card s7' }, h('div', { class: 'ch' }, h('h2', { text: 'Radar de intrusão · Honeypot' }), h('div', { class: 'sp' }), this.badge, this.ackBtn), this.hp, h('div', { style: { marginTop: '10px' } }, this.alerts));

      this.vipIn = h('input', { class: 'field', placeholder: 'Nome do contato (ex.: Lívia)', maxlength: 40, autocomplete: 'off' });
      this.vipIn.addEventListener('keydown', (e) => { if (e.key === 'Enter') addVip(); });
      this.pending = h('div', { class: 'list' }); this.vips = h('div', { class: 'list' });
      const vip = h('div', { class: 'card s5' }, h('div', { class: 'ch' }, h('h2', { text: 'Lista VIP · Alexa' })),
        h('div', { class: 'sub', style: { marginBottom: '6px' }, text: 'Notificações pendentes agora' }), this.pending,
        h('div', { class: 'row', style: { margin: '14px 0 8px' } }, this.vipIn, h('button', { class: 'btn primary sm', type: 'button', onclick: addVip }, 'Adicionar')),
        this.vips, h('div', { class: 'sub', style: { marginTop: '10px' }, text: 'A Pi recebe só o NOME do remetente (MacroDroid), nunca o texto. Quem não é VIP nem é gravado.' }));
      root.append(h('div', { class: 'grid' }, radar, vip));
    },
    renderAlerts(d) {
      const nb = CC.badge(!d ? 'OFFLINE' : d.nao_reconhecidos > 0 ? 'OFFLINE' : 'ONLINE');
      nb.textContent = !d ? 'SEM RESPOSTA' : d.nao_reconhecidos > 0 ? `${d.nao_reconhecidos} ALERTA(S)` : 'SEM ALERTAS';
      this.badge.replaceWith(nb); this.badge = nb;
      this.ackBtn.disabled = !d || d.nao_reconhecidos === 0;
      CC.clear(this.hp); CC.clear(this.alerts);
      if (!d) { this.hp.textContent = 'sem resposta da Pi'; return; }
      const hp = d.honeypot || {};
      if (!d.habilitado) this.hp.textContent = 'Honeypot desligado (CC_HONEYPOT=0).';
      else if (!hp.ativo) this.hp.textContent = 'Honeypot SEM portas ativas — ' + (Object.entries(hp.falhas || {}).map(([p, e]) => `${p}: ${e}`).join('; ') || 'iniciando…');
      else this.hp.textContent = `Iscas ativas nas portas ${hp.portas.join(', ')}` + (Object.keys(hp.falhas || {}).length ? ` · falhou: ${Object.keys(hp.falhas).join(', ')}` : '') + '. Qualquer conexão a elas é suspeita.';
      if (!d.alertas.length) this.alerts.append(h('div', { class: 'sub', text: 'Nenhuma intrusão registrada.' }));
      for (const a of d.alertas.slice(0, 25)) {
        this.alerts.append(h('div', { class: 'li mono' + (a.acked ? '' : ' unack') },
          h('span', { class: 'badge ' + (a.acked ? 'mute' : 'bad'), text: KIND[a.kind] || a.kind }),
          h('span', { class: 'grow', style: { fontSize: a.acked ? '13px' : '16px', fontWeight: a.acked ? 400 : 700 }, text: `${a.src_ip}${a.port ? ':' + a.port : ''}${a.count > 1 ? '  ×' + a.count : ''}${a.kind === 'portscan' && a.detail ? '  ' + a.detail.replace('varredura de portas: ', '→ ') : ''}` }),
          h('span', { class: 'sub', text: new Date(a.last_ts * 1000).toLocaleString('pt-BR', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit' }) })));
      }
    },
    async renderVip() {
      const r = await CC.get('/api/vip'); CC.clear(this.vips); CC.clear(this.pending);
      if (!r.ok) { this.vips.append(CC.empty('Sem resposta', CC.err(r))); return; }
      if (!r.data.pendentes.length) this.pending.append(h('div', { class: 'sub', text: 'nenhum VIP com mensagem pendente' }));
      for (const p of r.data.pendentes) this.pending.append(h('div', { class: 'li unack' }, h('b', { class: 'grow', text: p.nome }), h('span', { class: 'sub', text: `${p.count} notif. · ${fmt.clock(p.last_ts)}` }),
        h('button', { class: 'btn sm', type: 'button', onclick: async () => { await CC.post('/api/notificacao/clear', { remetente: p.nome }); this.renderVip(); } }, 'Limpar')));
      if (!r.data.vips.length) this.vips.append(CC.empty('Nenhum VIP', 'cadastre nomes como Lívia, Iara, Eduardo'));
      for (const v of r.data.vips) this.vips.append(h('div', { class: 'li' }, h('span', { class: 'grow', text: v.name }),
        h('button', { class: 'btn sm danger', type: 'button', 'aria-label': 'Remover ' + v.name, onclick: async () => { await CC.del('/api/vip/' + v.id); this.renderVip(); } }, '✕')));
    },
    onshow() { this.renderVip(); },
  });

  async function addVip() {
    const t = CC.tabs.sec, nome = t.vipIn.value.trim();
    if (!nome) return;
    const r = await CC.post('/api/vip', { nome });
    if (r.ok) { t.vipIn.value = ''; t.renderVip(); } else CC.toast(CC.err(r), 'bad');
  }
  async function poll() {
    const r = await CC.get('/api/security/alerts');
    if (r.ok) { CC.setAlert(r.data.nao_reconhecidos); if (CC.tabs.sec.built) CC.tabs.sec.renderAlerts(r.data); }
    else if (CC.tabs.sec.built) CC.tabs.sec.renderAlerts(null);
  }
  CC.poll('alerts', poll, 5000);                                     // global: o Alerta Vermelho vale em qualquer aba
  CC.poll('vip', () => CC.tabs.sec.renderVip(), 10000, ['sec']);
  document.addEventListener('click', (e) => { if (e.target.closest('#b-alert')) CC.show('sec'); });

  // ---------------------------------------------------------------- console (rodapé)
  CC.initConsole = function () {
    const form = CC.$('#con-form'), input = CC.$('#con-in'), out = CC.$('#con-out'), box = CC.$('#con');
    const hist = []; let hi = 0;
    const line = (cls, text) => { out.append(h('div', { class: 'ln ' + cls, text })); out.scrollTop = out.scrollHeight; while (out.childNodes.length > 200) out.firstChild.remove(); };
    const toggle = (open) => { box.classList.toggle('open', open ?? !box.classList.contains('open')); CC.$('#con-toggle').textContent = box.classList.contains('open') ? '▾' : '▴'; };
    CC.$('#con-toggle').addEventListener('click', () => toggle());
    input.addEventListener('keydown', (e) => {
      if (e.key === 'ArrowUp' && hist.length) { hi = Math.max(0, hi - 1); input.value = hist[hi] || ''; e.preventDefault(); }
      if (e.key === 'ArrowDown' && hist.length) { hi = Math.min(hist.length, hi + 1); input.value = hist[hi] || ''; e.preventDefault(); }
    });
    form.addEventListener('submit', async (e) => {
      e.preventDefault();
      const cmd = input.value.trim(); if (!cmd) return;
      hist.push(cmd); hi = hist.length; input.value = '';
      toggle(true); line('cmd', '› ' + cmd);
      if (/^(clear|limpar tela)$/i.test(cmd)) { CC.clear(out); return; }
      const r = await CC.post('/api/console/exec', { comando: cmd }, { timeout: 90000 });
      if (!r.ok) { line('er', CC.err(r)); return; }
      line(r.data.ok ? '' : 'er', r.data.saida || '(sem saída)');
      if (r.data.segundos > 1) line('mt', `[${r.data.segundos}s]`);
      CC.tick(true);
    });
  };
})();
