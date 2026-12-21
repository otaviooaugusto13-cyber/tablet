/* Aba 5 · Dropzone (arquivos + prancheta + QR) — também é a única aba do modo convidado (QR com #drop=TOKEN) */
(function () {
  'use strict';
  const { h, fmt } = CC;

  CC.registerTab('drop', 'Dropzone', {
    build(root) {
      this.files = h('div', { class: 'list' }); this.usage = h('div', { class: 'sub' });
      this.board = h('div', { class: 'list' });
      this.input = h('input', { type: 'file', multiple: true, style: { display: 'none' } });
      this.input.addEventListener('change', () => { upload([...this.input.files]); this.input.value = ''; });
      this.zone = h('div', { class: 'drop', role: 'button', tabindex: 0, onclick: () => this.input.click() }, h('b', { text: 'Toque para enviar arquivos' }), h('div', { class: 'sub', text: 'ou arraste para cá' }));
      for (const ev of ['dragenter', 'dragover']) this.zone.addEventListener(ev, (e) => { e.preventDefault(); this.zone.classList.add('over'); });
      for (const ev of ['dragleave', 'drop']) this.zone.addEventListener(ev, (e) => { e.preventDefault(); this.zone.classList.remove('over'); });
      this.zone.addEventListener('drop', (e) => upload([...e.dataTransfer.files]));
      this.text = h('textarea', { class: 'field', placeholder: 'Cole um texto ou link para compartilhar com os outros aparelhos…', maxlength: 4000 });
      this.qr = h('div', { class: 'qr' }); this.qrUrl = h('div', { class: 'sub mono', style: { wordBreak: 'break-all' } });
      const clearBtn = h('button', { class: 'btn danger sm', type: 'button', onclick: async (e) => {
        if (!(await CC.confirm({ title: 'Limpar Dropzone', text: 'Apagar TODOS os arquivos da Dropzone? A prancheta de texto é mantida.', label: 'Apagar arquivos', danger: true }))) return;
        await CC.act(e.currentTarget, () => CC.del('/api/dropzone/clear')); this.refresh();
      } }, '🗑 Limpar arquivos');
      const qrCard = h('div', { class: 'card s4' }, h('div', { class: 'ch' }, h('h2', { text: 'QR · abrir no celular' })), h('div', { class: 'row', style: { flexWrap: 'nowrap', alignItems: 'flex-start' } }, this.qr, h('div', { class: 'col' }, this.qrUrl, h('div', { class: 'sub', text: 'Escaneie para abrir a Dropzone na rede local.' }))));
      const filesCard = h('div', { class: 'card ' + (CC.guest ? 's12' : 's8') }, h('div', { class: 'ch' }, h('h2', { text: 'Arquivos' }), h('div', { class: 'sp' }), this.usage, CC.guest ? null : clearBtn), this.zone, this.input, h('div', { style: { marginTop: '12px' } }, this.files));
      const boardCard = h('div', { class: 'card s12' }, h('div', { class: 'ch' }, h('h2', { text: 'Prancheta compartilhada' })), this.text,
        h('div', { class: 'row', style: { margin: '10px 0' } }, h('button', { class: 'btn primary sm', type: 'button', onclick: (e) => sendText(e.currentTarget) }, 'Enviar para a prancheta')), this.board);
      root.append(h('div', { class: 'grid' }, filesCard, CC.guest ? null : qrCard, boardCard));
    },
    onshow() { this.refresh(); this.loadQR(); },

    async refresh() {
      const [f, b] = await Promise.all([CC.get('/api/dropzone/files'), CC.get('/api/dropzone/clipboard')]);
      CC.clear(this.files); CC.clear(this.board);
      if (f.ok) {
        this.usage.textContent = `${fmt.bytes(f.data.usado)} de ${fmt.bytes(f.data.cota)}`;
        if (!f.data.arquivos.length) this.files.append(h('div', { class: 'sub', text: 'nenhum arquivo' }));
        for (const a of f.data.arquivos) this.files.append(h('div', { class: 'li' }, h('span', { class: 'grow', text: a.name }), h('span', { class: 'sub mono', text: fmt.bytes(a.size) }),
          h('button', { class: 'btn sm', type: 'button', onclick: () => download(a) }, '⬇ Baixar')));
      } else this.files.append(CC.empty('Sem resposta da Pi', CC.err(f)));
      if (b.ok) {
        if (!b.data.itens.length) this.board.append(h('div', { class: 'sub', text: 'prancheta vazia' }));
        for (const i of b.data.itens) {
          const isUrl = /^https?:\/\/\S+$/i.test(i.text);
          this.board.append(h('div', { class: 'li' }, h('span', { class: 'grow', style: { whiteSpace: 'pre-wrap', userSelect: 'text' }, text: i.text }),
            isUrl ? h('a', { class: 'btn sm', href: i.text, target: '_blank', rel: 'noopener noreferrer' }, 'Abrir') : null,
            h('button', { class: 'btn sm', type: 'button', onclick: () => copy(i.text) }, 'Copiar'),
            h('button', { class: 'btn sm danger', type: 'button', 'aria-label': 'Apagar', onclick: async () => { await CC.del('/api/dropzone/clipboard/' + i.id); this.refresh(); } }, '✕')));
        }
      }
    },
    async loadQR() {
      if (CC.guest) { CC.clear(this.qr); this.qrUrl.textContent = ''; return; }
      const r = await CC.get('/api/dropzone/qr');
      CC.clear(this.qr);
      if (!r.ok) { this.qr.append(h('div', { class: 'sub', style: { color: '#000', fontSize: '11px' }, text: CC.err(r) })); return; }
      const svg = new DOMParser().parseFromString(r.data.svg, 'text/html').body.firstElementChild;   // SVG gerado pela própria Pi (segno); parser HTML dá o namespace SVG
      if (svg && svg.tagName.toLowerCase() === 'svg') this.qr.append(document.importNode(svg, true));
      this.qrUrl.textContent = r.data.endereco + (r.data.convidado ? '  (convidado: só Dropzone)' : '');
    },
  });

  async function upload(files) {
    if (!files.length) return;
    for (const f of files) {
      CC.toast(`Enviando ${f.name}…`);
      const fd = new FormData(); fd.append('file', f, f.name);
      const r = await CC.api('POST', '/api/dropzone/upload', fd, { timeout: 600000 });
      CC.toast(r.ok ? `${f.name} enviado` : `${f.name}: ${CC.err(r)}`, r.ok ? 'ok' : 'bad');
    }
    CC.tabs.drop.refresh();
  }
  async function download(a) {                       // fetch + blob: o token nunca vai na URL
    const r = await CC.api('GET', '/api/dropzone/download/' + a.id, undefined, { blob: true, timeout: 600000 });
    if (!r.ok) { CC.toast('Falha ao baixar: ' + CC.err(r), 'bad'); return; }
    const url = URL.createObjectURL(r.blob);
    const el = h('a', { href: url, download: a.name }); document.body.append(el); el.click(); el.remove();
    setTimeout(() => URL.revokeObjectURL(url), 60000);
  }
  async function sendText(btn) {
    const t = CC.tabs.drop, text = t.text.value.trim();
    if (!text) return;
    const r = await CC.act(btn, () => CC.post('/api/dropzone/clipboard', { texto: text }), 'enviado');
    if (r.ok) { t.text.value = ''; t.refresh(); }
  }
  async function copy(text) {
    try { await navigator.clipboard.writeText(text); CC.toast('Copiado', 'ok'); } catch (e) { CC.toast('Selecione o texto e copie manualmente (o navegador bloqueou a área de transferência em HTTP)', 'bad'); }
  }
  CC.poll('drop', () => CC.tabs.drop.refresh(), 8000, ['drop']);
})();
