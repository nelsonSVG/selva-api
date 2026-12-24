# Instalar Selva API en tu Mac (Sebas / Flor)

Selva API es un gateway local: tus agentes (ZCode, KiloCode, OpenCode,
DeepSeek Harness, Codex, Claude Code) hablan con
`http://127.0.0.1:8768/v1` y Selva API rota entre proveedores gratuitos,
retirando solo los modelos que dejaron de ser gratis.

## Instalación sin Terminal (recomendada)

1. Abre el instalador `Selva-API-2.1.dmg`.
2. Arrastra **Selva API** a la carpeta **Applications**.
3. Abre **Selva API** desde Applications (si macOS pide confirmación,
   pulsa **Abrir** una vez).
4. La app instala sola el servidor local, lo deja levantado en
   `http://127.0.0.1:8768` y abre el panel. No hace falta escribir
   comandos ni instalar Python: el instalador ya incluye el runtime.

El servicio se llama `com.svgvisual.selva-api` y se mantiene activo
mientras el Mac esté encendido. En el menú **Selva API** hay una opción
**Iniciar Selva API al iniciar sesión** (activada por defecto):

- Activada: el servicio arranca solo al iniciar sesión y sigue arriba.
- Desactivada: el servicio arranca cuando abres la app y también sigue
  arriba hasta cerrar sesión o reiniciar.

Los archivos del servidor quedan en
`~/Library/Application Support/Selva API/selva-api` y los datos locales
en `~/.config/svgvisual/selva/data`. Tus claves se guardan en el Llavero
de macOS.

### Instalación por código (alternativa)

Desde esta carpeta (la que contiene `server.py`), en Terminal:

```sh
sh install.sh
```

Eso instala el servicio con arranque automático al iniciar sesión
(`com.svgvisual.selva-api`, solo loopback) y deja el comando
`~/.local/bin/selva-api` por si quieres iniciarlo a mano.

## Primer arranque

1. Abre el panel: `http://127.0.0.1:8768` (la app **Selva API** lo abre
   y espera al servidor con reintentos).
2. En **Proveedores**, pega **tus** API keys gratuitas. Se guardan
   cifradas en tu Llavero de macOS, nunca en el catálogo.
3. Selva consulta los catálogos al iniciar, al guardar una clave y cada
   hora. Si el proveedor no publica precios verificables, no se presume
   que un modelo sea gratuito. Las pruebas de chat y herramientas usan
   mensajes sintéticos y consumen cuota.
4. Selva revisa agentes y disponibilidad de OpenRouter cada 10 minutos.
   Si un agente conserva una lista en memoria, vuelve a abrirlo.
5. APINEX requiere una clave y cuota propias. Solo aparecen modelos
   [PROMO] comprobados, hasta dos nuevos por ciclo. No participan en Auto.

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

- **“Selva API no respondió” en la app:** pulsa **Reintentar**. Si sigue
  igual, mira el registro en
  `~/.config/svgvisual/selva/data/selva-api.log`. La app nunca te deja
  en una pantalla muerta sin botón.
- **401 en un proveedor:** vuelve a pegar la key en el panel.
  Nunca la pegues en la terminal ni en comandos.
- **No arranca al iniciar sesión:** abre la app y revisa que
  **Iniciar Selva API al iniciar sesión** esté marcado en el menú
  **Selva API**.
