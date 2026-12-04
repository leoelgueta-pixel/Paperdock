from pathlib import Path
from PIL import Image, ImageDraw


def crear_icono_paperdock(ruta_salida: Path) -> None:
    size = 512
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # 1. Fondo redondeado azul moderno (#1E293B con borde #3B82F6)
    margen = 24
    draw.rounded_rectangle(
        [margen, margen, size - margen, size - margen],
        radius=110,
        fill="#1E293B",
        outline="#3B82F6",
        width=12,
    )

    # 2. Hoja trasera apilada (gris azulado)
    draw.rounded_rectangle([140, 95, 390, 355], radius=24, fill="#64748B")

    # 3. Hoja principal frontal (blanca)
    draw.rounded_rectangle([115, 125, 365, 385], radius=24, fill="#F8FAFC")

    # Líneas de texto simuladas en la hoja
    for y in (175, 215, 255):
        draw.rounded_rectangle([150, y, 310, y + 16], radius=8, fill="#94A3B8")

    # 4. Línea láser de escaneo (cian brillante #38BDF8)
    draw.rounded_rectangle([95, 290, 385, 304], radius=7, fill="#38BDF8")

    # 5. Bandeja / Muelle inferior ("Dock" en azul eléctrico #2563EB)
    draw.rounded_rectangle([90, 345, 422, 435], radius=28, fill="#2563EB")
    draw.rounded_rectangle([195, 375, 317, 393], radius=9, fill="#DBEAFE")

    # Guardar en formato .ico multi-resolución para Windows
    ruta_salida.parent.mkdir(parents=True, exist_ok=True)
    img.save(
        ruta_salida,
        format="ICO",
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )
    print(f"Icono generado correctamente en: {ruta_salida}")


if __name__ == "__main__":
    crear_icono_paperdock(Path(__file__).resolve().parent / "paperdock.ico")
