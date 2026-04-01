import re
import json
import anthropic
import streamlit as st
import feedparser
import requests
from bs4 import BeautifulSoup
from datetime import datetime

# ── Página ────────────────────────────────────────────────────────────────────

st.set_page_config(
    page_title="Noticias MDP",
    page_icon="🗞️",
    layout="wide",
)

st.title("🗞️ Noticias de Mar del Plata")
st.caption("Scraping de La Capital, Qué Digital, 0223 y La Tecla · Análisis con Claude")

# ── Sidebar ───────────────────────────────────────────────────────────────────

with st.sidebar:
    st.header("⚙️ Configuración")

    api_key = st.text_input(
        "API Key de Anthropic",
        type="password",
        help="Conseguila en console.anthropic.com",
    )

    st.divider()
    st.subheader("Fuentes")
    fuentes_seleccionadas = st.multiselect(
        "¿Qué diarios incluir?",
        ["La Capital", "Qué Digital", "0223", "La Tecla"],
        default=["La Capital", "Qué Digital", "0223", "La Tecla"],
    )

    max_notas = st.slider("Notas por fuente", 3, 20, 10)

    st.divider()
    st.subheader("Análisis IA")
    idioma_respuesta = st.selectbox("Idioma del análisis", ["Español", "English"], index=0)

    st.divider()
    st.caption("Requiere: `pip install streamlit anthropic feedparser requests beautifulsoup4`")

# ── Helpers scraping ──────────────────────────────────────────────────────────

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36"
    )
}


def scrapear_rss(nombre, rss_url, max_n):
    """Parsea un feed RSS y devuelve lista de notas."""
    try:
        feed = feedparser.parse(rss_url)
        notas = []
        for entry in feed.entries[:max_n]:
            resumen = BeautifulSoup(
                entry.get("summary", ""), "html.parser"
            ).get_text(separator=" ", strip=True)
            notas.append({
                "fuente":  nombre,
                "titulo":  entry.get("title", "Sin título").strip(),
                "url":     entry.get("link", ""),
                "resumen": resumen[:500],
            })
        return notas
    except Exception as e:
        st.warning(f"⚠️ Error en {nombre}: {e}")
        return []


def scrapear_0223(max_n):
    """Scraping HTML de 0223.com.ar"""
    try:
        resp = requests.get("https://www.0223.com.ar/", headers=HEADERS, timeout=10)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")
        notas = []
        vistos = set()
        for a in soup.find_all("a", href=True):
            href = a["href"]
            if not href.startswith("http"):
                href = "https://www.0223.com.ar" + href
            titulo_tag = a.find(["h1", "h2", "h3"])
            titulo = titulo_tag.get_text(strip=True) if titulo_tag else a.get_text(strip=True)
            titulo = titulo.strip()
            if titulo and len(titulo) > 20 and href not in vistos:
                notas.append({
                    "fuente":  "0223",
                    "titulo":  titulo,
                    "url":     href,
                    "resumen": "",
                })
                vistos.add(href)
            if len(notas) >= max_n:
                break
        return notas
    except Exception as e:
        st.warning(f"⚠️ Error en 0223: {e}")
        return []


def scrapear_la_tecla(max_n):
    """Scraping HTML de La Tecla Mar del Plata."""
    try:
        url_listado = "https://www.lateclamardelplata.com.ar/Actualidad"
        base_url    = "https://www.lateclamardelplata.com.ar"
        patron      = re.compile(r"^/\d+-")
        resp = requests.get(url_listado, headers=HEADERS, timeout=10)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")
        links_notas = []
        vistos = set()
        for a in soup.find_all("a", href=True):
            href = a["href"]
            if patron.match(href) and href not in vistos:
                h = a.find(["h1", "h2"])
                titulo = h.get_text(strip=True) if h else a.get_text(strip=True)
                if titulo:
                    links_notas.append({"titulo_lista": titulo, "url": base_url + href})
                    vistos.add(href)
            if len(links_notas) >= max_n:
                break
        notas = []
        for item in links_notas:
            try:
                r = requests.get(item["url"], headers=HEADERS, timeout=10)
                r.raise_for_status()
                s = BeautifulSoup(r.text, "html.parser")
                titulo_tag = s.find("h1")
                titulo = titulo_tag.get_text(strip=True) if titulo_tag else item["titulo_lista"]
                parrafos = s.find_all("p")
                cuerpo = " ".join(
                    p.get_text(strip=True) for p in parrafos[:3]
                    if len(p.get_text(strip=True)) > 40
                )
                notas.append({
                    "fuente":  "La Tecla",
                    "titulo":  titulo,
                    "url":     item["url"],
                    "resumen": cuerpo[:500],
                })
            except Exception:
                pass
        return notas
    except Exception as e:
        st.warning(f"⚠️ Error en La Tecla: {e}")
        return []


# ── Análisis con Claude ───────────────────────────────────────────────────────

def analizar_con_claude(nota: dict, api_key: str, idioma: str) -> dict:
    """Llama a Claude para resumir y detectar temas de una nota."""
    client = anthropic.Anthropic(api_key=api_key)

    contenido = f"Título: {nota['titulo']}\n"
    if nota.get("resumen"):
        contenido += f"Texto: {nota['resumen']}"

    prompt = f"""Analizá la siguiente noticia periodística y respondé SOLO con un JSON válido con este formato exacto, sin texto adicional ni markdown:
{{"resumen": "resumen en 2 oraciones máximo", "temas": ["tema1", "tema2", "tema3"]}}

La respuesta debe estar en {idioma}.

Noticia:
{contenido}"""

    try:
        message = client.messages.create(
            model="claude-sonnet-4-5",
            max_tokens=300,
            messages=[{"role": "user", "content": prompt}],
        )
        texto = message.content[0].text.strip()
        texto = re.sub(r"```json|```", "", texto).strip()
        resultado = json.loads(texto)
        return {
            "resumen_ia": resultado.get("resumen", ""),
            "temas":      resultado.get("temas", []),
        }
    except Exception as e:
        return {"resumen_ia": f"Error: {e}", "temas": []}


# ── UI principal ──────────────────────────────────────────────────────────────

col_btn, col_info = st.columns([2, 3])
with col_btn:
    correr = st.button("🔍 Scrapear y analizar", type="primary", use_container_width=True)
with col_info:
    if not api_key:
        st.warning("⚠️ Ingresá tu API Key en el sidebar para el análisis con IA.")

if not correr:
    st.info("Configurá las opciones en el sidebar y presioná el botón para comenzar.")
    st.stop()

if not fuentes_seleccionadas:
    st.error("Seleccioná al menos una fuente.")
    st.stop()

# ── Scraping ──────────────────────────────────────────────────────────────────

todas_las_notas = []

with st.status("Scrapeando fuentes…", expanded=True) as status_scraping:
    if "La Capital" in fuentes_seleccionadas:
        st.write("📰 La Capital…")
        notas = scrapear_rss("La Capital", "https://www.lacapitalmdp.com/feed/", max_notas)
        todas_las_notas += notas
        st.write(f"   → {len(notas)} notas")

    if "Qué Digital" in fuentes_seleccionadas:
        st.write("📰 Qué Digital…")
        notas = scrapear_rss("Qué Digital", "https://quedigital.com.ar/feed/", max_notas)
        todas_las_notas += notas
        st.write(f"   → {len(notas)} notas")

    if "0223" in fuentes_seleccionadas:
        st.write("📰 0223…")
        notas = scrapear_0223(max_notas)
        todas_las_notas += notas
        st.write(f"   → {len(notas)} notas")

    if "La Tecla" in fuentes_seleccionadas:
        st.write("📰 La Tecla…")
        notas = scrapear_la_tecla(max_notas)
        todas_las_notas += notas
        st.write(f"   → {len(notas)} notas")

    status_scraping.update(
        label=f"✅ Scraping completo — {len(todas_las_notas)} notas recolectadas",
        state="complete",
    )

if not todas_las_notas:
    st.error("No se pudo obtener ninguna nota. Revisá tu conexión o las fuentes.")
    st.stop()

# ── Análisis IA ───────────────────────────────────────────────────────────────

if api_key:
    with st.status("Analizando con Claude…", expanded=True) as status_ia:
        progreso = st.progress(0)
        total = len(todas_las_notas)
        for i, nota in enumerate(todas_las_notas):
            st.write(f"   {nota['titulo'][:65]}…")
            analisis = analizar_con_claude(nota, api_key, idioma_respuesta)
            nota["resumen_ia"] = analisis["resumen_ia"]
            nota["temas"]      = analisis["temas"]
            progreso.progress((i + 1) / total)
        status_ia.update(label="✅ Análisis completo", state="complete")
else:
    for nota in todas_las_notas:
        nota["resumen_ia"] = ""
        nota["temas"]      = []

# ── Resultados ────────────────────────────────────────────────────────────────

st.divider()

# Métricas
fuentes_unicas = list(dict.fromkeys(n["fuente"] for n in todas_las_notas))
cols = st.columns(len(fuentes_unicas) + 1)
with cols[0]:
    st.metric("Total de notas", len(todas_las_notas))
for i, fuente in enumerate(fuentes_unicas):
    count = sum(1 for n in todas_las_notas if n["fuente"] == fuente)
    with cols[i + 1]:
        st.metric(fuente, count)

st.divider()

# Tabs por fuente
tabs = st.tabs(fuentes_unicas)
for tab, fuente in zip(tabs, fuentes_unicas):
    with tab:
        notas_fuente = [n for n in todas_las_notas if n["fuente"] == fuente]
        for nota in notas_fuente:
            with st.expander(f"📰 {nota['titulo']}", expanded=False):

                # Temas como badges
                if nota.get("temas"):
                    st.markdown("  ".join(f"`{t}`" for t in nota["temas"]))

                # Resumen IA
                if nota.get("resumen_ia"):
                    st.info(f"🤖 **Resumen:** {nota['resumen_ia']}")

                # Resumen original
                if nota.get("resumen"):
                    texto = nota["resumen"]
                    st.caption(texto[:300] + "…" if len(texto) > 300 else texto)

                st.markdown(f"[🔗 Leer nota completa]({nota['url']})")

st.caption(f"Última actualización: {datetime.now().strftime('%d/%m/%Y %H:%M')}")
