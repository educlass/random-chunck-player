# Random Chunk Player

Aplicativo desktop leve e fluido baseado em **FFmpeg / FFprobe** + **FastAPI** + **HTML5**, que carrega 1 vídeo, múltiplos vídeos ou pastas inteiras e os reproduz em **blocos virtuais de X minutos** em ordem **100% randômica e sem repetição**, até que 100% do tempo de todos os vídeos tenha sido assistido.

## Requisitos

- **Python 3.10+**
- **FFmpeg & FFprobe** (`ffmpeg`, `ffprobe` no `PATH`)
- **Zenity** (opcional, recomendado no Linux para diálogos nativos; fallback automático para `tkinter`)
- Navegador baseado em Chromium (`google-chrome`, `chromium`, `brave`, `edge`) para abrir em janela dedicada `--app` (fallback para navegador padrão)

## Como executar

```bash
./run.sh
```

Ou manualmente:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python main.py
```

Opções de linha de comando:
- `--no-browser`: inicia apenas o servidor local sem abrir janela
- `--port <porta>`: define uma porta específica (padrão: porta livre dinâmica)

## Atalhos de Teclado

| Tecla | Ação |
| --- | --- |
| `Espaço` | Play / Pause |
| `←` / `→` | Voltar / Avançar 10s (dentro do bloco) |
| `P` / `N` | Bloco anterior / Próximo bloco |
| `↑` / `↓` | Aumentar / Diminuir volume |
| `M` | Mudo |
| `F` ou duplo clique | Tela cheia |
| `B` | Mostrar / Ocultar painel lateral |

## Testes

```bash
.venv/bin/pytest tests/ -v
```

## Modo Servidor Ubuntu 24/7 (Rede Local / Celular)

Você pode rodar o Random Chunk Player em um Ubuntu Server e assistir pelo celular, TV ou outro PC na mesma rede como um canal de streaming em loop infinito (com ~0% de CPU ociosa quando ninguém está conectado):

1. Instale os pré-requisitos no servidor:
   ```bash
   sudo apt update && sudo apt install -y ffmpeg python3-venv
   ```

2. Instale e ative o serviço `systemd` (caminho no servidor: `/home/edu/app/random-chunck-player`):
   ```bash
   sudo cp /home/edu/app/random-chunck-player/deploy/random-chunk-player.service /etc/systemd/system/
   sudo systemctl daemon-reload
   sudo systemctl enable --now random-chunk-player
   sudo ufw allow 8090/tcp
   ```
   > *(Opcional)* Para iniciar automaticamente com uma pasta fixa no boot, descomente `--media-dir ... --chunk-minutes 5 --live --loop` no arquivo `.service`.

3. **Operação do serviço (com limpeza automática do log ao iniciar/parar):**
   ```bash
   sudo systemctl start random-chunk-player
   sudo systemctl stop random-chunk-player
   sudo systemctl restart random-chunk-player
   sudo systemctl status random-chunk-player
   ```
   - Acompanhar logs ao vivo: `tail -f ~/.cache/random-chunk-player/server.log`
   - Limpar histórico do `journalctl` (se necessário): `sudo journalctl --vacuum-size=50M`

4. **Fallback manual (caso precise rodar fora do serviço):**
   ```bash
   cd /home/edu/app/random-chunck-player
   ./run.sh --host 0.0.0.0 --port 8090 --no-browser --cache-dir ~/.cache/random-chunk-player
   ```

5. Acesse no celular, TV ou PC pela rede em `http://<IP-DO-SERVIDOR>:8090` (ou `http://<hostname>.local:8090` com `avahi-daemon`). Use **Servidor** (ou `+ Pasta`/`+ Vídeos`) para selecionar os vídeos, defina o tamanho do bloco e clique em **● Canal 24/7 (Loop)**.
