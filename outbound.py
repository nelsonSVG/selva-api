"""Identidad de salida de Selva API hacia proveedores.

Groq y otros frentes con Cloudflare bloquean el User-Agent por defecto de
Python (403 intermitente). Todas las peticiones salientes se identifican
con este UA; es descriptivo, no suplanta un navegador.
"""
USER_AGENT = "SelvaAPI/2.0 (gateway local; contact: ops@svgvisual.com)"
