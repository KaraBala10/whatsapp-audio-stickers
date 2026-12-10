# Audio Stickers para WhatsApp

Extensión para WhatsApp Web que convierte un video, una imagen o un GIF en un sticker con sonido. También acepta links de YouTube.

## Instalación

```sh
git clone https://github.com/JuanKeiner/whatsapp-audio-stickers.git
```

### Chrome (o Edge, Brave)

1. Abrí `chrome://extensions` y activá **Modo de desarrollador**.
2. **Cargar extensión sin empaquetar** → elegí la carpeta `whatsapp-audio-stickers`.

### Firefox (140 o más nuevo)

1. Abrí `about:debugging#/runtime/this-firefox`.
2. **Cargar complemento temporal…** → elegí `manifest.json`.

Firefox la quita al cerrarse, así que hay que cargarla de nuevo en cada inicio.

### Links de YouTube

Necesitás Python 3.10+, `ffmpeg` y `node`. Después, una sola vez:

```sh
helper/install.sh                      # Linux: queda corriendo como servicio
python3 helper/youtube_helper.py       # macOS / Windows: dejalo abierto mientras lo usás
```

En macOS / Windows instalá antes yt-dlp con `python3 -m pip install "yt-dlp[default]"`.

## Uso

Abrí [web.whatsapp.com](https://web.whatsapp.com), tocá el ícono de la extensión, elegí un archivo o pegá un link, recortá la parte que querés y apretá **Send**.

Si YouTube deja de bajar, volvé a correr `helper/install.sh` para actualizar yt-dlp.
