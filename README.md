# Plataforma de scraping para Portalinmobiliario

La plataforma ahora está enfocada en mostrar **solamente publicaciones nuevas del día (UTC)**.

## Ejecutar

```bash
python app.py
```

Abre en el navegador: `http://localhost:5000`

## Botones en la UI

1. **Buscar nuevas reales**
   - Intenta scrapear desde Portalinmobiliario.
   - Si tu entorno tiene bloqueo de red/proxy, el botón igual funciona y muestra un mensaje de error controlado.

2. **Cargar demo (para probar botones)**
   - Inserta/actualiza publicaciones de ejemplo del día para que puedas interactuar sin depender de internet.

3. **Limpiar nuevas de hoy**
   - Elimina de la BD las publicaciones cuya fecha de creación sea hoy.

## Qué muestra la plataforma

- Solo registros con `fecha_creacion = hoy (UTC)`.
- Cantidad de nuevas del día.
- Tarjetas con título, precio, ubicación, atributos y enlace.

## Opcional

Puedes cambiar puerto/host:

```bash
python app.py --host 0.0.0.0 --port 8000
```
