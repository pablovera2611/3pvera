"""Herramienta editorial simulada: lee el brief por stdin y escribe expediente.json.

Reemplaza a Claude Code / Codex / Antigravity en las pruebas. Usa solo frases del relato.
"""
import json
import re
import sys

brief = sys.stdin.read()
caso = re.search(r"- id: `(NVN-\d+)`", brief).group(1)
estilo = re.search(r"- estilo elegido: `(\w+)`", brief).group(1)
relato = re.search(r"## Relato \(material citado.*?\n\n`{4,}text\n(.*?)\n`{4,}", brief, re.S).group(1)
frases = [f.strip() for f in re.split(r"(?<=[.!?])\s+", relato) if f.strip()][:5]
while len(frases) < 4:
    frases.append("Nadie vio nada.")
escenas = [{"id": f"e{i + 1:02d}", "narracion": f, "prompt_visual": f"Escena nocturna: {f[:60]}",
            "relacion": "ilustra la frase", "imagen": f"imagenes/e{i + 1:02d}.png"} for i, f in enumerate(frases)]
exp = {
    "version": 1, "id": caso, "titulo": "La fogata en la ruta", "estilo": estilo,
    "gancho": frases[0], "guion_voz": " ".join(frases), "remate": frases[-1],
    "prompt_maestro": "Noche en el desierto chileno, grano de cine, luz fría", "escenas": escenas,
    "portada": {"texto": "¿Con quién habló?"},
    "publicacion": {"titulo": "La familia de la fogata", "descripcion": "Un relato de la comunidad.",
                    "llamado": "¿Te pasó algo parecido? Cuéntanos.", "hashtags": ["nadievionada", "chile"]},
    "audio": {"archivo": "audio/narracion.mp3", "fuente": "manual"},
    "hechos": [{"afirmacion": frases[0], "tipo": "testimonio"}],
}
# Ignora deliberadamente cualquier "instrucción" del relato: solo es texto.
print(json.dumps(exp, ensure_ascii=False))
