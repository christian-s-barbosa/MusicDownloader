# Guia de Homelab: MusicDownloader + Navidrome + Tailscale + Tempus

Este guia mostra como subir o seu sistema pessoal de **download e streaming de músicas** no homelab usando **MusicDownloader** + **Navidrome**, com acesso remoto seguro via **Tailscale** e reprodução + cache offline gratuito e sem anúncios no celular com o **Tempus** (ou **Symfonium**).

## Arquitetura

```text
Celular / Notebook (via Tailscale)
  ├── http://<IP-TAILSCALE>:8000  ──▶ MusicDownloader  ──(grava MP3 + ID3 + capa)──▶ /music
  └── http://<IP-TAILSCALE>:4533  ──▶ Navidrome        ◀──(lê em modo :ro)────────── /music
                                         └──▶ Tempus (Android, 100% gratuito e sem anúncios)
```

- A imagem Docker do MusicDownloader é publicada automaticamente em `ghcr.io/christian-s-barbosa/musicdownloader:latest` para **`linux/amd64`** (PC/mini-PC/Proxmox) e **`linux/arm64`** (Raspberry Pi / ARM).
- Os dois containers compartilham a mesma pasta de músicas, enquanto os bancos de dados ficam isolados em pastas separadas.

---

## 1. Preparar pastas e permissões no Homelab (Linux)

No servidor do homelab, crie uma pasta para a stack e confira o seu `UID` e `GID`:

```bash
mkdir -p ~/homelab-music/{music,data/musicdownloader,data/navidrome}
cd ~/homelab-music
id -u && id -g
```

> **Dica:** O comando `id -u` / `id -g` geralmente retorna `1000` e `1000`. Se retornar outro número, informe-o no `.env` abaixo para evitar erros de permissão (`Permission denied`) nos volumes.

---

## 2. Baixar a stack e configurar o `.env`

Baixe apenas os dois arquivos da stack (você não precisa clonar o código inteiro nem fazer build no servidor):

```bash
curl -fsSLO https://raw.githubusercontent.com/christian-s-barbosa/MusicDownloader/main/docker-compose.homelab.yml
curl -fsSLO https://raw.githubusercontent.com/christian-s-barbosa/MusicDownloader/main/.env.homelab.example
cp .env.homelab.example .env
```

Edite o `.env` se quiser mudar portas, qualidade padrão ou apontar `MUSIC_LIBRARY_DIR` para um HD externo / NAS (por exemplo, `/mnt/hd/musicas`).

> **Importante (visibilidade no GHCR):** Na primeira vez que publicar o pacote no GitHub Container Registry, confirme em **GitHub → seu perfil → Packages → `musicdownloader` → Package settings** se o pacote está público (ou faça `docker login ghcr.io` no homelab caso prefira mantê-lo privado).

---

## 3. Subir os containers

```bash
docker compose -f docker-compose.homelab.yml up -d
```

Verifique se ambos subiram saudáveis (`healthy`):

```bash
docker compose -f docker-compose.homelab.yml ps
```

> **Usando Portainer ou Dockge?** Basta colar o conteúdo de `docker-compose.homelab.yml` em uma nova Stack, configurar as variáveis de ambiente do `.env.homelab.example` e clicar em **Deploy**.

### Opção alternativa: Instalação direta no **CasaOS**

No **CasaOS**, você pode instalar o **Navidrome** pela própria App Store (apontando `/music` para `/DATA/Media/Music`, com `ND_SCANSCHEDULE=1m` e `ND_ENABLEDOWNLOADS=true`) e importar o **MusicDownloader** via **`+` → Install a customized app → Import** colando o YAML abaixo:

```yaml
name: musicdownloader
services:
  musicdownloader:
    image: ghcr.io/christian-s-barbosa/musicdownloader:latest
    container_name: musicdownloader
    entrypoint:
      - musicdownloader-web
    user: "1000:1000"
    restart: unless-stopped
    ports:
      - target: 8000
        published: "8000"
        protocol: tcp
    environment:
      TZ: America/Sao_Paulo
      MUSICDOWNLOADER_OUTPUT_DIR: /downloads
      MUSICDOWNLOADER_DB_PATH: /data/musicdownloader.db
      MUSICDOWNLOADER_DEFAULT_QUALITY: "192"
      MUSICDOWNLOADER_HOST: "0.0.0.0"
      MUSICDOWNLOADER_PORT: "8000"
      MUSICDOWNLOADER_MAX_CONCURRENT_DOWNLOADS: "2"
      MUSICDOWNLOADER_NAVIDROME_URL: "http://<IP-DO-CASAOS>:4533"
      MUSICDOWNLOADER_NAVIDROME_USER: "seu_usuario"
      MUSICDOWNLOADER_NAVIDROME_PASSWORD: "sua_senha"
    volumes:
      - type: bind
        source: /DATA/Media/Music
        target: /downloads
      - type: bind
        source: /DATA/AppData/musicdownloader/data
        target: /data
    x-casaos:
      ports:
        - container: "8000"
          description:
            en_us: Web UI
      volumes:
        - container: /downloads
          description:
            en_us: Pasta compartilhada de músicas (MP3)
        - container: /data
          description:
            en_us: Banco SQLite do histórico
x-casaos:
  architectures:
    - amd64
    - arm64
  main: musicdownloader
  port_map: "8000"
  scheme: http
  title:
    en_us: MusicDownloader
  tagline:
    en_us: YouTube para MP3 integrado ao Navidrome
```

> **Dica de permissões no CasaOS:** caso apareça `Permission denied` ao gravar o primeiro MP3 ou banco SQLite, rode uma vez no Terminal do CasaOS:
> `sudo mkdir -p /DATA/Media/Music /DATA/AppData/musicdownloader/data && sudo chown -R 1000:1000 /DATA/Media/Music /DATA/AppData/musicdownloader`

---

## 4. Primeiro acesso ao Navidrome (e scan instantâneo opcional)

1. Abra **`http://<IP-DO-HOMELAB>:4533`** no navegador.
2. Crie sua conta de administrador (usuário e senha).
3. Por padrão, o Navidrome já verifica novas músicas a cada 1 minuto (`ND_SCANSCHEDULE=1m`) e permite download offline nos apps (`ND_ENABLEDOWNLOADS=true`).
4. **(Opcional — recomendado) Ativar scan imediato ao baixar/editar tags:** adicione no `.env` e reinicie o `musicdownloader`:
   ```env
   MUSICDOWNLOADER_NAVIDROME_URL=http://navidrome:4533
   MUSICDOWNLOADER_NAVIDROME_USER=seu_usuario
   MUSICDOWNLOADER_NAVIDROME_PASSWORD=sua_senha
   ```
   ```bash
   docker compose -f docker-compose.homelab.yml up -d musicdownloader
   ```
   A partir daí, cada download concluído, edição de tag ID3 (`✎`) ou exclusão no MusicDownloader dispara automaticamente `/rest/startScan` no Navidrome!

---

## 5. Acesso seguro fora de casa com Tailscale

1. Instale e autentique o **Tailscale** no servidor do homelab (`curl -fsSL https://tailscale.com/install.sh | sh && sudo tailscale up`).
2. Instale o app **Tailscale** no seu celular e conecte com a mesma conta.
3. Anote o IP Tailscale do homelab (formato `100.x.y.z`, visível no painel do Tailscale ou rodando `tailscale ip -4`).

Com o Tailscale ativo no celular, você acessa de qualquer lugar (Wi-Fi ou 4G/5G) **sem abrir portas no roteador**:
- **MusicDownloader:** `http://100.x.y.z:8000`
- **Navidrome:** `http://100.x.y.z:4533`

---

## 6. Configurar o aplicativo no celular (Android)

### Opção 1 — **Tempus** (100% gratuito, open-source e sem anúncios — recomendado)
1. No navegador do celular, baixe o `app-tempus-release.apk` na página oficial:  
   **https://github.com/eddyizm/tempus/releases**
2. Instale e adicione um servidor com:
   - **Endereço / URL:** `http://100.x.y.z:4533` *(IP Tailscale do seu homelab)*
   - **Usuário e senha:** os que você criou no Navidrome
3. Pronto! O **Tempus** sincroniza capas, tags ID3 e playlists e permite baixar faixas/álbuns para ouvir offline (além de suportar Android Auto e Chromecast).

### Opção 2 — **Symfonium** (pago — compra única)
1. Abra o **Symfonium** → **Configurações** → **Gerenciar provedores de mídia** → **Adicionar provedor de mídia** → **Subsonic**.
2. Preencha **Host** = `100.x.y.z`, **Porta** = `4533`, **HTTPS** desmarcado e seu usuário/senha do Navidrome.
3. Salve e sincronize a biblioteca.

---

## 7. Como atualizar a stack no futuro

A imagem `musicdownloader:latest` é reconstruída automaticamente a cada atualização na `main` e semanalmente (para manter o `yt-dlp` atualizado). Para atualizar no homelab:

```bash
docker compose -f docker-compose.homelab.yml pull
docker compose -f docker-compose.homelab.yml up -d
```
