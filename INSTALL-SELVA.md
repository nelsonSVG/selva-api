# Instalar Selva API en tu Mac (Sebas / Flor)

Selva API es un gateway local: tus agentes (ZCode, KiloCode, OpenCode,
DeepSeek Harness, Codex, Claude Code) hablan con
`http://127.0.0.1:8768/v1` y Selva rota entre proveedores gratuitos,
retirando solo los modelos que dejaron de ser gratis.

## Requisitos

- macOS 12 o superior
- Python 3.9 o superior (`python3 --version`)
- Puerto `8768` libre
- Tus propias API keys gratuitas (una por proveedor que quieras usar)

## Instalación

Desde esta carpeta (la que contiene `server.py`):

```sh
sh install.sh
```

Eso instala el servicio con arranque automático al iniciar sesión
(`com.svgvisual.selva-api`, solo loopback) y deja el comando
`~/.local/bin/selva-api` por si quieres iniciarlo a mano.

## Primer arranque

1. Abre el panel: `http://127.0.0.1:8768`
   (o la app **Selva API**, que ahora espera al servidor con
   reintentos en vez de fallar al instante).
2. En **Proveedores**, pega **tus** API keys gratuitas. Se guardan
   cifradas en tu Llavero de macOS, nunca en el catálogo.
3. Pulsa **Sincronizar catálogo** (o espera al ciclo automático de
   4 horas): Selva retira los modelos que pasaron a pago y agrega
   los nuevos gratis.
4. En **Conexión**, pulsa **Conectar todos** para apuntar tus agentes
   a Selva sin tocar tus otras cuentas.

## Qué NO incluye este paquete

- Ninguna clave de Nelson ni de otra persona.
- Tu `catalog.json` personal: se crea desde `catalog.example.json`.
- Tu token local de gateway: se genera nuevo en tu Mac.

Cada quien usa sus cuentas. Una cuenta por proveedor: no crees
cuentas extra para multiplicar cuotas.

## Desinstalar

```sh
sh uninstall.sh
```

## Problemas frecuentes

- **“Selva API no respondió” en la app:** abre
  `http://127.0.0.1:8768/health` en el navegador. Si no responde,
  mira `~/.config/svgvisual/selva/data/selva-api.log`.
- **401 en un proveedor:** vuelve a pegar la key en el panel.
  Nunca la pegues en la terminal ni en comandos.
