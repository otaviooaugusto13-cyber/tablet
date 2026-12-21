/* Aba 2 · Dispositivos & Consoles */
(function () {
  'use strict';
  const { h, dash } = CC;

  function card(title, cls) { const badge = h('span'); const body = h('div'); const el = h('div', { class: 'card ' + cls }, h('div', { class: 'ch' }, h('h2', { text: title }), h('div', { class: 'sp' }), badge), body); el.badge = badge; el.body = body; return el; }
  function setBadge(c, s) { const b = CC.badge(s); c.badge.replaceWith(b); c.badge = b; }
  const note = (t) => h('div', { class: 'sub', text: t });

  CC.registerTab('devices', 'Dispositivos', {
    build(root) {
      this.c = { pc: card('Desktop PC (LAN)', 's6'), obs: card('Modo Live · OBS Studio', 's6'), ps5: card('PlayStation 5', 's4'), sw: card('Nintendo Switch', 's4'), nb: card('Notebook Dell', 's4'), lights: card('Lâmpadas & LEDs · Tuya local', 's12') };
      const c = this.c;
      root.append(h('div', { class: 'grid' }, c.pc, c.obs, c.ps5, c.sw, c.nb, c.lights));
      this.lightsBody = c.lights.body;
      c.lights.body.append(CC.empty('Carregando…'));
      this.renderDevices();
    },
    onshow() { this.renderDevices(); },

    renderDevices() {
      const d = CC.data.devices, c = this.c;
      for (const k of ['pc', 'obs', 'ps5', 'sw', 'nb']) CC.clear(c[k].body);
      if (!d) { for (const k of ['pc', 'obs', 'ps5', 'sw', 'nb']) { setBadge(c[k], 'OFFLINE'); c[k].body.append(note('sem resposta da Pi')); } return; }

      // PC
      const pc = d.pc; setBadge(c.pc, pc.estado);
      c.pc.body.append(note(pc.estado === 'ONLINE' ? `detectado por ${pc.metodo || dash}${pc.ms != null ? ' · ' + pc.ms + ' ms' : ''}${pc.obs ? ' — ' + pc.obs : ''}` : pc.motivo || 'não responde (desligado, ou ICMP/SSH bloqueado no firewall)'),
        h('div', { class: 'row', style: { marginTop: '12px' } },
          h('button', { class: 'btn primary', type: 'button', disabled: pc.estado === 'ONLINE', onclick: (e) => CC.act(e.currentTarget, () => CC.post('/api/pc/wake'), 'Wake-on-LAN enviado') }, '⏻ Ligar (Wake-on-LAN)'),
          h('button', { class: 'btn danger', type: 'button', disabled: pc.estado !== 'ONLINE', onclick: async (e) => {
            if (!(await CC.confirm({ title: 'Desligar PC', text: 'Enviar "shutdown /s /t 10" por SSH ao Desktop? Salve seu trabalho: ele desliga em 10 segundos.', label: 'Desligar', danger: true }))) return;
            CC.act(e.currentTarget, () => CC.post('/api/pc/shutdown', { confirm: true }, { timeout: 25000 }), 'desligamento agendado');
          } }, '⏼ Desligar (SSH)')));

      // OBS
      const o = d.obs; setBadge(c.obs, o.estado);
      if (o.estado === 'ONLINE') {
        const sceneRow = h('div', { class: 'row' });
        for (const s of o.cenas || []) sceneRow.append(h('button', { class: 'btn sm' + (s === o.cena_atual ? ' primary' : ''), type: 'button', onclick: (e) => CC.act(e.currentTarget, () => CC.post('/api/obs/scene', { cena: s }).then(refresh), 'cena: ' + s) }, s));
        c.obs.body.append(
          h('div', { class: 'row', style: { marginBottom: '10px' } }, o.no_ar ? CC.badge('ON AIR') : h('span', { class: 'badge mute', text: 'fora do ar' }), o.gravando ? h('span', { class: 'badge warn', text: '● gravando' }) : ''),
          h('div', { class: 'sub', style: { marginBottom: '6px' }, text: 'Cena' }), sceneRow,
          h('div', { class: 'row', style: { marginTop: '12px' } },
            h('button', { class: 'btn' + (o.mic_mudo ? ' danger' : ''), type: 'button', disabled: o.mic_mudo == null, onclick: (e) => CC.act(e.currentTarget, () => CC.post('/api/obs/mute', {}).then(refresh)) },
              o.mic_mudo == null ? 'Mic indisponível' : o.mic_mudo ? '🔇 Mic MUTADO · tocar p/ ativar' : '🎙 Mic ativo · tocar p/ mutar')),
          o.mic_erro ? note(`Microfone "${o.mic_input}": ${o.mic_erro} (ajuste CC_OBS_MIC_INPUT)`) : '');
      } else c.obs.body.append(note(o.estado === 'STANDBY' ? 'PC desligado — o controle do OBS volta quando ele ligar.' : o.motivo || ''));

      // PS5
      const p = d.ps5; setBadge(c.ps5, p.estado);
      c.ps5.body.append(note(p.estado === 'REPOUSO' ? 'em modo de repouso — pode ser acordado' : p.estado === 'ONLINE' ? 'ligado' : p.motivo || ''),
        h('div', { class: 'row', style: { marginTop: '12px' } }, h('button', { class: 'btn primary', type: 'button', disabled: p.estado === 'ONLINE' || CC.waiting(p.estado), onclick: (e) => CC.act(e.currentTarget, () => CC.post('/api/ps5/wake', {}, { timeout: 25000 }).then(refresh), 'PS5 acordando') }, '⏻ Acordar PS5')),
        p.estado !== 'ONLINE' && !CC.waiting(p.estado) && p.pode_acordar === false ? note('defina CC_PS5_WAKE_CMD para habilitar o botão') : '');

      // Switch / Notebook (só monitoramento)
      const sw = d.switch; setBadge(c.sw, sw.estado); c.sw.body.append(note(sw.estado === 'ONLINE' ? `respondendo (${sw.metodo}${sw.ms != null ? ', ' + sw.ms + ' ms' : ''})` : sw.motivo || ''));
      const nb = d.notebook; setBadge(c.nb, nb.estado); c.nb.body.append(note(nb.estado === 'ONLINE' ? `respondendo (${nb.metodo}) · somente monitoramento` : nb.motivo || 'somente monitoramento (sem Wake-on-LAN: disco com LUKS2)'));
    },

    async renderLights() {
      const r = await CC.get('/api/lights', { timeout: 15000 });
      const b = this.lightsBody; CC.clear(b);
      if (!r.ok) { b.append(note('sem resposta da Pi')); return; }
      const d = r.data;
      if (CC.waiting(d.estado)) { b.append(CC.empty('AGUARDANDO CONFIGURAÇÃO', d.motivo)); return; }
      b.append(h('div', { class: 'row', style: { marginBottom: '6px' } },
        h('button', { class: 'btn sm primary', type: 'button', onclick: (e) => CC.act(e.currentTarget, () => CC.post('/api/lights/toggle', { id: 'all', on: true }, { timeout: 20000 }).then(refreshLights)) }, 'Ligar todas'),
        h('button', { class: 'btn sm', type: 'button', onclick: (e) => CC.act(e.currentTarget, () => CC.post('/api/lights/toggle', { id: 'all', on: false }, { timeout: 20000 }).then(refreshLights)) }, 'Desligar todas')));
      for (const l of d.luzes) {
        const row = h('div', { class: 'lamp' }, h('div', {}, h('b', { text: l.name }), ' ', CC.badge(l.estado), l.motivo ? h('span', { class: 'sub', text: ' ' + l.motivo }) : null),
          h('button', { class: 'btn sm', type: 'button', disabled: l.estado === 'OFFLINE', onclick: (e) => CC.act(e.currentTarget, () => CC.post('/api/lights/toggle', { id: l.id }, { timeout: 15000 }).then(refreshLights)) }, l.estado === 'ON' ? 'Desligar' : 'Ligar'));
        if (l.kind === 'bulb' && l.estado !== 'OFFLINE' && l.brilho != null) {
          const sl = h('input', { type: 'range', min: 1, max: 100, value: l.brilho, 'aria-label': 'Brilho ' + l.name });
          sl.addEventListener('change', () => CC.act(null, () => CC.post('/api/lights/set', { id: l.id, brilho: +sl.value }, { timeout: 15000 }).then(refreshLights)));
          row.append(sl);
        }
        b.append(row);
      }
    },
  });

  const refresh = async (r) => { setTimeout(() => CC.tick(true), 1200); CC.pollers.find((p) => p.name === 'devices').last = 0; return r; };
  const refreshLights = async (r) => { CC.tabs.devices.renderLights(); return r; };
  CC.poll('lights', () => CC.tabs.devices.renderLights(), 12000, ['devices']);
})();
