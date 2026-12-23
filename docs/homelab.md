# Guia de Homelab: MusicDownloader + Navidrome + Tailscale + Symfonium

Este guia mostra como subir o seu sistema pessoal de **download e streaming de músicas** no homelab usando **MusicDownloader** + **Navidrome**, com acesso remoto seguro via **Tailscale** e reprodução + cache offline no celular com o **Symfonium**.

## Arquitetura

```text
Celular / Notebook (via Tailscale)
  ├── http://<IP-TAILSCALE>:8000  ──▶ MusicDownloader  ──(grava MP3 + ID3 + capa)──▶ /music
  └── http://<IP-TAILSCALE>:4533  ──▶ Navidrome        ◀──(lê em modo :ro)────────── /music
                                         └──▶ Symfonium (streaming + download offline)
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

## 6. Configurar o Symfonium (Android)

1. Abra o **Symfonium** → **Configurações** → **Gerenciar provedores de mídia** → **Adicionar provedor de mídia** → **Subsonic**.
2. Preencha:
   - **Host:** `100.x.y.z` (IP Tailscale do seu homelab, ou o nome MagicDNS)
   - **Porta:** `4533`
   - **HTTPS:** desmarcado (o tráfego já é criptografado ponta a ponta pelo túnel WireGuard do Tailscale)
   - **Usuário e senha:** os que você criou no Navidrome
3. Salve e sincronize a biblioteca.
4. Para ouvir sem internet, toque no menu de qualquer faixa, álbum ou playlist no Symfonium e escolha **Cache offline / Baixar**.

---

## 7. Como atualizar a stack no futuro

A imagem `musicdownloader:latest` é reconstruída automaticamente a cada atualização na `main` e semanalmente (para manter o `yt-dlp` atualizado). Para atualizar no homelab:

```bash
docker compose -f docker-compose.homelab.yml pull
docker compose -f docker-compose.homelab.yml up -d
```
