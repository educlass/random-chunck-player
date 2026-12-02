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

2. Inicie o servidor usando uma pasta de cache na sua `home` (sem precisar de `sudo`):
   ```bash
   ./run.sh --host 0.0.0.0 --port 8080 --no-browser --cache-dir ~/.cache/random-chunk-player
   ```

Depois, abra `http://<IP-DO-SERVIDOR>:8080` no navegador do celular, use o botão **Servidor** (ou `+ Pasta`/`+ Vídeos`) para escolher os arquivos, defina o tamanho do bloco e clique em **● Canal 24/7 (Loop)**.

Para subir automaticamente no boot com `systemd`:
1. Ajuste `User`, `WorkingDirectory` e (opcionalmente) `--media-dir ... --live --loop` em `deploy/random-chunk-player.service`.
2. Instale e ative o serviço:
   ```bash
   sudo mkdir -p /var/cache/random-chunk-player && sudo chown $USER:$USER /var/cache/random-chunk-player
   sudo cp deploy/random-chunk-player.service /etc/systemd/system/
   sudo systemctl daemon-reload
   sudo systemctl enable --now random-chunk-player
   sudo ufw allow 8080/tcp
   ```
3. (Opcional) Instale `avahi-daemon` para acessar via `http://<hostname>.local:8080`.
