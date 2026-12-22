# Command Center · Painel + Agente da Raspberry Pi

Central de controle 24/7: **Raspberry Pi 3** (agente Flask) + **HUD** (dark/glassmorphism) aberto no **Galaxy Tab A9**,
acessível do **S24 Ultra** e do notebook por **Tailscale** (sem abrir portas no roteador).

```
Tab A9 / S24 / notebook ──Tailscale──▶  Raspberry Pi 3  ── LAN ──▶ PC (WoL/SSH/OBS) · PS5 · Switch · luzes Tuya · tablet (ADB)
        (HUD em /web)                   ├─ pi/app.py  (Flask + waitress, porta 5055)
                                        ├─ OctoPrint (USB → Neptune 3) · Pi-hole · fauxmo · Tailscale
                                        └─ SQLite (alertas, VIPs, Dropzone) — sem frameworks pesados
Windows ── windows_agent.py ──POST telemetria real──▶ Pi
S24 ── MacroDroid ──▶ /rotina/bom-dia · /rotina/cheguei · /api/notificacao
Voz: SOMENTE Alexa (Voice Monkey). O tablet é 100% visual/touch.
```

## O que o painel mostra (e o que ele NUNCA faz)

**Regra zero: nenhum dado fake.** Não há arrays de exemplo, IPs fixos, dispositivos inventados nem fallback que finge "online". Um card só existe quando um coletor **real** confirmou o dado. Sem fonte, o módulo some do painel e aparece em *Admin → Diagnóstico* com o motivo real.

| Aba | Conteúdo |
|---|---|
| Visão Geral | HUD dinâmico (CSS flex-wrap): só cards online; os que sobram se reagrupam e esticam, sem buracos. Notebook desconectado = card some; volta com transição |
| Controle & Casa | Luzes com feedback real (spinner → verde só se o aparelho confirmou → vermelho com o erro), Cheguei/Saí/Reset, rotinas, PC/PS5/tela/impressora (só se configurados) |
| Rede & Serviços | IP/MAC/hostname/latência dos dispositivos (varredura real), gateway, Tailscale, Pi-hole, latência de jogos, alertas, ferramentas |
| Admin | Conexão (URL, token, teste de latência), Diagnóstico por módulo ("Testar agora"), Exibição (nomes, tempos, limites, módulos), Logs reais com filtro, Aparência (tema escuro/claro, escala, densidade) |

Estrutura: `pi/` (API Flask, serve `web/`), `web/` (front em ES modules, sem build), `agent/` (agente do PC/notebook), `hub/` (relay Render), `windows_agent/`.
`GET /api/hud` é a fonte única do front: cada módulo traz `estado` (`online|offline|unconfigured|error`), `visivel` e o `motivo` real.

### Rede (IP real, sem hardcode)
A Pi e o `agent.py` descobrem sozinhos o IP da LAN, o do Tailscale (100.64.0.0/10), a interface e o gateway (rota padrão) — `GET /api/network/info`. Para forçar: `CC_GATEWAY`, `CC_LAN_IFACE`, `CC_LAN_CIDR`. Se um IP configurado estiver fora da sua sub-rede (ex.: `192.68.3.19` em vez de `192.168.3.19`), *Admin → Diagnóstico* avisa e sugere a correção.

### Luzes (controle verificado)
Drivers: `tuya_local`, `tuya_cloud` (Smart Life), `smartthings`, `http` (veja `pi/lights.example.json` e `.env.example`). Após cada comando a Pi **relê o estado** até bater (`CC_LIGHTS_VERIFY_S`, padrão 2,5 s); se não bater, retorna erro `nao_confirmado`. Erros viram HTTP: 504 timeout, 502 token inválido/offline/IP inalcançável/não confirmado, 503 não configurado, 404 luz desconhecida. `POST /api/lights/test` lê (sem acionar) e devolve latência e erro exato.

### Periféricos
Mouse/teclado/headset/relógio só aparecem com fonte real: `POST /api/peripherals/report` (tokens hook/pc/api), `agent/peripherals.json` ou Home Assistant. Dado mais velho que `CC_PERIPH_TTL_S` (300 s) some. Nunca há `0%` inventado.

### Presença
Mantida a janela de 45 s do pulso da porta. O fallback por falta de ping é configurável: `.env` (`ABSENCE_TIMEOUT_MINUTES`, `STALE_TIMEOUT_MINUTES`) ou *Admin → Exibição* (vale na hora, persiste em `pi/data/settings.json`).

> ⚠️ O zip original tinha `agent/.env` com chaves do hub. Gere novas (`CC_MASTER_KEY`, `CC_VIEWER_TOKEN`) e remova do histórico (`git rm --cached agent/.env`). Esta entrega não o inclui.

---

## 1. Raspberry Pi 3 (Raspberry Pi OS Lite)

```bash
sudo apt update && sudo apt install -y python3-venv git adb traceroute whois dnsutils iputils-ping openssh-client
# Tailscale
curl -fsSL https://tailscale.com/install.sh | sh && sudo tailscale up
# Projeto
git clone <seu-repo> ~/command-center && cd ~/command-center/pi
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
cp .env.example .env && nano .env        # gere tokens: python3 -c "import secrets;print(secrets.token_urlsafe(32))"
.venv/bin/python app.py                  # teste: http://IP-DA-PI:5055
```

**Tokens (um por escopo, todos diferentes):** `CC_API_TOKEN` (painel, obrigatório) · `CC_HOOK_TOKEN` (MacroDroid/Alexa: só gatilhos) · `CC_PC_TOKEN` (windows_agent: só telemetria) · `CC_DROP_TOKEN` (QR: só Dropzone).

**Portas (evita briga):** OctoPrint = 5000 · Flask = **5055** (por isso não usei 5000) · Pi-hole: mova a web para 8080 e confira:
```bash
sudo pihole-FTL --config webserver.port 8080 && sudo systemctl restart pihole-FTL
```
Serviço 24/7 (ajuste usuário/caminho no arquivo; limita o backend a 180 MB de RAM):
```bash
sudo cp cc-pi.service /etc/systemd/system/ && sudo systemctl enable --now cc-pi && journalctl -u cc-pi -f
```

### Tailscale + HTTPS (recomendado para o tablet)
```bash
sudo tailscale serve --bg 5055     # → https://nome-da-pi.seu-tailnet.ts.net
```
Abra **essa URL HTTPS** no Chrome do tablet/celular: é a mesma origem do HUD e da API (sem CORS), e só em HTTPS funcionam **instalar como app**, **tela sempre acesa** (⚙ do HUD) e **copiar da prancheta**. Na 1ª abertura o HUD pede o `CC_API_TOKEN` (⚙).

**Painel no Render (opcional):** em `CC_ALLOWED_ORIGINS` ponha a URL do Render, e no ⚙ do HUD use como endereço a URL `https://…ts.net` da Pi (HTTP puro seria bloqueado por *mixed content*).

## 2. Desktop Windows (telemetria, WoL, SSH, OBS)

**Telemetria real:**
```powershell
cd windows_agent; pip install -r requirements.txt
copy .env.example .env   # CC_PI_URL=http://IP-DA-PI:5055  e  CC_PC_TOKEN=<o mesmo da Pi>
python windows_agent.py
```
Para iniciar com o Windows: Agendador de Tarefas → "Ao fazer logon" → `pythonw.exe windows_agent.py`. A GPU vem do `nvidia-smi`; temperatura da CPU só com o **LibreHardwareMonitor** (*Options → Remote Web Server*, `CC_LHM_URL`). Sem sensor = `—` no HUD (nada é inventado).

**Wake-on-LAN:** BIOS → *Wake on LAN / PCIe*; Gerenciador de Dispositivos → placa de rede → *Ativar por Magic Packet*; desative a *Inicialização rápida*; PC no **cabo**. Preencha `CC_PC_MAC`.

**Desligar via SSH (chave, sem senha):**
```powershell
Add-WindowsCapability -Online -Name OpenSSH.Server~~~~0.0.1.0
Set-Service sshd -StartupType Automatic; Start-Service sshd
```
Na Pi: `ssh-keygen -t ed25519 -f ~/.ssh/id_ed25519_cc -N ""` e copie a chave pública para `C:\ProgramData\ssh\administrators_authorized_keys` (se o usuário for administrador; depois `icacls C:\ProgramData\ssh\administrators_authorized_keys /inheritance:r /grant "SYSTEM:F" /grant "Administrators:F"`) ou para `%USERPROFILE%\.ssh\authorized_keys`. Teste na Pi: `ssh -i ~/.ssh/id_ed25519_cc USUARIO@IP-DO-PC hostname`. Preencha `CC_PC_SSH_USER/KEY`.
O firewall do Windows bloqueia ping por padrão; o status usa telemetria → ping → TCP (22/3389/445), então funciona mesmo assim.

**OBS (Modo Live):** OBS → *Ferramentas → Configurações do WebSocket* → ativar, porta 4455, definir senha → `CC_OBS_PASSWORD`. Ajuste `CC_OBS_MIC_INPUT` ao nome exato da fonte de microfone. O badge **ON AIR** aparece no topo quando o OBS está transmitindo.

## 3. PS5
O status (`ONLINE` / `REPOUSO` / `OFFLINE`) vem de uma consulta DDP na UDP **9302**. Para **acordar**, instale o `ps5-wake` seguindo o README dele, gere/obtenha a credencial e ponha o **comando completo** (exatamente como o README do `ps5-wake` manda, com o IP e a credencial do seu PS5) em `CC_PS5_WAKE_CMD`. Habilite *Ativar PS5 pela rede* e *Manter conexão à internet* no modo de repouso.

## 4. Luzes Tuya/Smart Life (local)
Uma vez, no PC ou na Pi: `python -m tinytuya wizard` (precisa de conta no Tuya IoT Platform para baixar as *local keys*). Depois crie `pi/data/lights.json` a partir de `lights.example.json` (`kind`: `bulb` ou `switch`; `version`: 3.3/3.4/3.5 conforme o dispositivo). Dê IP fixo (reserva DHCP) às lâmpadas.

## 5. OctoPrint e Pi-hole
- **OctoPrint:** *Configurações → API → Application Keys* (ou Global API Key) → `CC_OCTOPRINT_API_KEY`. `CC_OCTOPRINT_URL=http://127.0.0.1:5000`. Pré-aquecer usa `CC_PLA_NOZZLE/CC_PLA_BED`. Home/pré-aquecer são **bloqueados durante a impressão**; Cancelar exige confirmação (no HUD **e** no servidor).
- **Pi-hole v6:** *Settings → Web interface/API → Configure app password* → `CC_PIHOLE_PASSWORD`; `CC_PIHOLE_URL=http://127.0.0.1:8080`. "Bloqueios" = resumo de 24 h do próprio Pi-hole.

## 6. Tablet por ADB Wi-Fi (Galaxy Tab A9)
Tablet: *Opções do desenvolvedor → Depuração sem fio* → **Parear dispositivo com código**. Na Pi:
```bash
adb pair IP-DO-TABLET:PORTA_DE_PAREAMENTO CODIGO
adb connect IP-DO-TABLET:PORTA_MOSTRADA_NA_TELA_PRINCIPAL_DA_DEPURACAO_SEM_FIO
```
Ponha `IP:PORTA` em `CC_ADB_TARGET`. **Limitação real do Android 11+:** a porta muda quando a Depuração sem fio é religada e ela pode desligar ao trocar de rede/reiniciar; nesse caso atualize `CC_ADB_TARGET` (ou, com o tablet ligado por USB uma vez, `adb tcpip 5555` fixa a porta até o próximo reboot). Ações: acordar (`keyevent 224`), apagar (`223`) e bloquear (`26`, só se a tela estiver acesa). Acordar **não** passa de PIN/senha: para o painel de mesa, deixe sem bloqueio ou use Smart Lock.

## 7. Alexa
**Voz (Voice Monkey):** crie a conta, um *Monkey* ligado ao seu Echo e ponha `CC_VOICEMONKEY_TOKEN` e `CC_VOICEMONKEY_DEVICE`. Sem isso, a frase só vai para o log (`journalctl -u cc-pi | grep ALEXA-FALLBACK`).

**"Alexa, ligar/desligar o computador" (fauxmo):**
```bash
python3 -m venv ~/fauxmo-venv && ~/fauxmo-venv/bin/pip install fauxmo
sed -i "s/COLE_AQUI_O_CC_HOOK_TOKEN/$(grep ^CC_HOOK_TOKEN= .env | cut -d= -f2)/" fauxmo_config.json && chmod 600 fauxmo_config.json
~/fauxmo-venv/bin/fauxmo -c ~/command-center/pi/fauxmo_config.json -vv     # depois, vire serviço systemd
```
Diga "Alexa, descubra dispositivos". O fauxmo usa UDP 1900 e a porta 52000. "Desligar" já envia `confirm:true` (a voz é a confirmação). O token de hook só alcança gatilhos, não o painel.

## 8. MacroDroid no S24 Ultra
Use o **IP Tailscale da Pi** (`100.x.y.z`) para funcionar também no 4G/5G. Em todas as ações *HTTP Request* (POST, `Content-Type: application/json`) adicione o header `Authorization: Bearer <CC_HOOK_TOKEN>`. Deixe o MacroDroid sem restrição de bateria.

| Macro | Gatilho | URL | Corpo |
|---|---|---|---|
| **Bom dia** | Carregador desconectado (+ restrição: 05:00–10:00 e 1×/dia) | `POST http://100.x.y.z:5055/rotina/bom-dia` | `{}` |
| **Cheguei** | Wi-Fi do quarto conectado / NFC / geofence | `POST …/rotina/cheguei` | `{}` |
| **Notificação VIP** | Notificação recebida (apps de mensagem) | `POST …/api/notificacao` | `{"remetente":"<texto mágico: TÍTULO da notificação>"}` |
| **Limpar** | Tela desbloqueada | `POST …/api/notificacao/clear` | `{}` |

Use só o **título** da notificação (nome do remetente) — nunca o texto. A Pi grava apenas remetentes que casam com a Lista VIP e descarta o resto. Modos e Rotinas da Samsung não faz requisições HTTP por conta própria; deixe-o só como gatilho adicional se quiser.

**Bom dia** fala: data/hora → clima e chance de chuva em Itapira (Open-Meteo) → Neptune 3 (só se estiver imprimindo) → mensagens (**só se houver VIP pendente**) → agenda (hook `AGENDA_PROVIDERS` em `cc/services/routines.py`) e acorda o tablet. **Cheguei** executa o Protocolo Trabalho (PC + tablet + luzes) e fala o briefing curto. Edite os passos em `proto_*` do mesmo arquivo.

## 9. Segurança / Honeypot
Iscas nas portas `CC_HONEYPOT_PORTS` (padrão 2222, 2323, 3389, 5900, 8081): qualquer conexão vira alerta; a mesma origem tocando ≥ `CC_SCAN_THRESHOLD` iscas em `CC_SCAN_WINDOW_S` s vira **PORT SCAN**. Com alerta não reconhecido o HUD inteiro muda para **vermelho** (`data-alert="true"`) até você tocar em *Reconhecer*. Ponha roteador/seu notebook em `CC_HONEYPOT_IGNORE` (apps tipo Fing disparam alerta de propósito). Limite honesto: scanner que só olha portas que **não** são isca não é visto.

## 10. Câmeras (go2rtc / MediaMTX)
Rode o **go2rtc** de preferência fora da Pi (ou só com *passthrough* H.264) e aponte `CC_CAM1_URL…CC_CAM4_URL` para `http://HOST:1984/stream.html?src=NOME`. Sem URL: `CÂMERA NÃO CONFIGURADA`. A Pi não grava nem transcodifica. Se o HUD estiver em HTTPS, a URL da câmera também precisa ser HTTPS.

## 11. API (resumo)
Todas exigem `Authorization: Bearer <token>` (exceto `GET /api/health`).

| Rota | Função |
|---|---|
| `GET /api/pi/status` | CPU, RAM, microSD, temp, uptime, `get_throttled`, alertas |
| `GET/POST /api/pc/telemetry` · `POST /api/pc/wake` · `POST /api/pc/shutdown` (`{"confirm":true}`) | PC |
| `GET /api/devices/status` · `POST /api/ps5/wake` · `GET /api/lights` · `POST /api/lights/toggle` / `set` · `POST /api/obs/scene` / `mute` · `POST /api/tablet/tela` (`on/off/lock`) | Dispositivos |
| `GET /api/octoprint/status` · `POST /api/octoprint/command` (`preheat_pla, cooldown, home, pause, resume, cancel`) | Impressora |
| `GET /api/pihole/status` · `POST /api/pihole/pause` (300 s) / `resume` · `GET /api/pihole/tail` | Pi-hole |
| `POST /api/nettools/run` (`ping, traceroute, whois, nslookup, portas`) · `GET /api/nettools/games` · `POST /api/nettools/scan` | NetTools |
| `POST /api/dropzone/upload` · `GET /files` · `GET /download/<id>` · `DELETE /clear` · `…/clipboard` · `GET /qr` | Dropzone |
| `GET /api/security/alerts` · `POST /api/security/alerts/ack` | Honeypot |
| `GET/POST /api/vip` · `DELETE /api/vip/<id>` · `POST /api/notificacao` / `clear` | VIP |
| `POST /rotina/bom-dia` · `POST /rotina/cheguei` · `POST /api/protocolos/<trabalho\|bancada\|boa-noite>` | Rotinas |
| `POST /api/console/exec` | Console por allowlist |
| `GET /api/hud` · `GET /api/network/info` · `GET /api/peripherals` · `POST /api/peripherals/report` · `POST /api/lights/test` | Painel / rede / periféricos |
| `GET/PUT /api/admin/settings` · `POST /api/admin/settings/reset` · `GET /api/admin/diagnostics` · `POST /api/admin/test/<módulo>` · `GET/DELETE /api/admin/logs` | Admin |

**Segurança do código:** tokens por escopo com comparação em tempo constante e bloqueio após falhas; CORS só para origens listadas; `subprocess` **sempre com lista** e `shell=False` (teste automático garante); alvos do NetTools validados (IP/hostname RFC‑1123); console por allowlist; IDs da Dropzone gerados no servidor (sem *path traversal*); uploads temporários vão para o disco (`pi/data/tmp`), não para a RAM; telemetria do PC por lista branca com faixas válidas.

## 12. Testes
```bash
cd pi && .venv/bin/python -m pytest -q          # 76 testes (API, luzes, rede, admin, logs, HUD)
cd agent && python -m pytest -q                 # 22 testes
cd web && node --test tests/*.test.js           # 15 testes (formatação, layout dinâmico, API, tema, cards)
```
**Verificado:** lógica e contratos HTTP com servidores de teste locais; no navegador (Chrome headless) o login, o card do notebook sumindo/voltando, troca de tema persistida, validação do Admin, diagnóstico e logs.
**NÃO verificado (precisa de hardware/contas reais):** lâmpadas Tuya/SmartThings reais, Voice Monkey, Pi-hole, OctoPrint, PS5, ADB, Home Assistant, agentes reais do PC/notebook, sensor de porta, comportamento do S24 em suspensão profunda. Cada um aparece no Diagnóstico com `ok|error|unconfigured` e o erro exato.

## Removido nesta versão
HUD por voz (`jarvis-voz.html`), `legado.html`, service worker antigo e todo dado simulado/demonstrativo. Rotas de Dropzone/VIP/console/câmeras continuam no backend, mas ainda não têm tela no painel novo.
