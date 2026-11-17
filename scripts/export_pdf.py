from __future__ import annotations

import argparse
import asyncio
import base64
import re
import sys
import threading
from contextlib import contextmanager
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

from playwright.async_api import async_playwright


def add_pdf_settings(html: str) -> str:
    """Make Reveal.js print one page per slide and keep fragments together."""
    html, replacements = re.subn(
        r"(\b(?:window\.)?Reveal\.initialize\s*\(\s*\{)",
        r"\1\n      pdfSeparateFragments: false,\n      pdfMaxPagesPerSlide: 1,",
        html,
        count=1,
    )
    if replacements != 1:
        raise ValueError(
            "Could not find a Reveal.initialize({...}) call in the HTML file. "
            "This exporter expects a Reveal.js presentation."
        )
    print_style = """
  <style id="codex-pdf-export-print-fixes">
    html.reveal-print .reveal .slides #ontology-operation-example-slide > .ontology-ttl-layout {
      position: relative;
      top: 84px;
      transform: none;
    }
    html.reveal-print .reveal .slides #ontology-network-slide > .ontology-graph-toolbar,
    html.reveal-print .reveal .slides #ontology-network-slide > .ontology-network-wrap,
    html.reveal-print .reveal .slides #mcp-generic-slide > .mcp-generic-flow,
    html.reveal-print .reveal .slides #mcp-generic-slide > .mcp-generic-code-row,
    html.reveal-print .reveal .slides #mcp-discovery-slide > .mcp-discovery-takeaway,
    html.reveal-print .reveal .slides #mcp-discovery-slide > .mcp-discovery-flow,
    html.reveal-print .reveal .slides #mcp-discovery-slide > .mcp-discovery-code-row {
      position: relative;
      top: var(--top-rule);
    }
    html.reveal-print .reveal .slides #ontology-network-slide > .ontology-network-wrap {
      height: 78% !important;
    }
  </style>
"""
    if "</head>" not in html:
        raise ValueError("The HTML file has no closing </head> tag.")
    html = html.replace("</head>", f"{print_style}</head>", 1)
    return html


async def capture_fair_risk_slide(browser, url: str, width: int, height: int) -> str | None:
    """Capture the fully revealed FAIR diagram before Reveal's print layout changes it."""
    screen_page = await browser.new_page(
        viewport={"width": width, "height": height},
        device_scale_factor=2,
    )
    try:
        screen_url = url.split("?", 1)[0] + "?view=slides"
        await screen_page.goto(screen_url, wait_until="load", timeout=60_000)
        await screen_page.wait_for_function(
            "window.Reveal && Reveal.isReady()", timeout=60_000
        )
        slide_index = await screen_page.evaluate(
            """() => Array.from(document.querySelectorAll('.reveal .slides > section'))
              .findIndex(slide => slide.id === 'fair-risk-slide')"""
        )
        if slide_index < 0:
            return None

        await screen_page.evaluate("index => Reveal.slide(index)", slide_index)
        await screen_page.wait_for_timeout(100)
        await screen_page.evaluate(
            """() => {
              const slide = document.querySelector('#fair-risk-slide');
              slide.querySelectorAll('.fair-node, .fair-link, .fair-fairbox, .fair-badge')
                .forEach(element => element.classList.add('fair-reveal'));
              slide.querySelectorAll('.fair-badge')
                .forEach(element => element.classList.add('show'));
              slide.querySelectorAll('.fair-chip')
                .forEach(element => element.classList.add('fair-show', 'broken'));
            }"""
        )
        await screen_page.wait_for_timeout(400)
        screenshot = await screen_page.locator("#fair-risk-slide").screenshot()
        return "data:image/png;base64," + base64.b64encode(screenshot).decode("ascii")
    finally:
        await screen_page.close()


@contextmanager
def serve_presentation(html_path: Path, html: str):
    """Serve the deck and its sibling asset folders over a temporary local URL."""
    root = html_path.parent.parent
    relative_html = html_path.relative_to(root).as_posix()

    class ExportHandler(SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            self.export_html_path = relative_html
            self.export_html = html
            super().__init__(*args, directory=str(root), **kwargs)

        def do_GET(self):
            request_path = unquote(urlsplit(self.path).path.lstrip("/"))
            if request_path == self.export_html_path:
                content = self.export_html.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(content)))
                self.end_headers()
                self.wfile.write(content)
                return
            super().do_GET()

        def log_message(self, _format, *_args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), ExportHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        address, port = server.server_address
        url = f"http://{address}:{port}/{quote(relative_html, safe='/')}?print-pdf"
        yield url
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


async def export_pdf(html_path: Path, output_path: Path) -> int:
    html = add_pdf_settings(html_path.read_text(encoding="utf-8-sig"))
    output_path.parent.mkdir(parents=True, exist_ok=True)
    page_errors: list[str] = []

    with serve_presentation(html_path, html) as url:
        async with async_playwright() as playwright:
            browser = await playwright.chromium.launch()
            try:
                page = await browser.new_page(
                    viewport={"width": 1920, "height": 1080},
                    device_scale_factor=1,
                )
                page.on("pageerror", lambda error: page_errors.append(str(error)))
                await page.goto(url, wait_until="load", timeout=60_000)
                await page.wait_for_function(
                    "window.Reveal && Reveal.isReady()", timeout=60_000
                )
                details = await page.evaluate(
                    """() => {
                      const config = Reveal.getConfig();
                      const positions = Reveal.getSlides().map(slide => {
                        const indices = Reveal.getIndices(slide);
                        return [indices.h, indices.v || 0];
                      });
                      return {
                        width: Number(config.width),
                        height: Number(config.height),
                        slides: positions
                      };
                    }"""
                )
                width = details["width"]
                height = details["height"]
                if not width or not height:
                    raise RuntimeError("Reveal.js did not provide a valid slide size.")

                fair_risk_image = await capture_fair_risk_slide(
                    browser, url, width, height
                )

                # Visit every slide so decks that draw charts or diagrams on
                # slide-change events have a chance to render before Reveal.js
                # converts the slide sections into print-page containers.
                await page.evaluate(
                    """positions => {
                      positions.forEach(position =>
                        Reveal.slide(position[0], position[1])
                      );
                    }""",
                    details["slides"],
                )
                await page.evaluate(
                    """async () => {
                      await document.fonts.ready;
                      await Promise.all(Array.from(document.images).map(image =>
                        image.decode().catch(() => {})
                      ));
                    }"""
                )
                await page.evaluate(
                    """async () => {
                      const videos = Array.from(document.querySelectorAll('video'));
                      const waitFor = (video, events) => new Promise(resolve => {
                        let timer = setTimeout(finish, 10000);
                        function finish() {
                          clearTimeout(timer);
                          events.forEach(event => video.removeEventListener(event, finish));
                          resolve();
                        }
                        events.forEach(event => video.addEventListener(event, finish, { once: true }));
                      });

                      for (const video of videos) {
                        video.muted = true;
                        video.pause();
                        if (video.readyState < HTMLMediaElement.HAVE_METADATA) {
                          const loaded = waitFor(video, ['loadedmetadata', 'error']);
                          video.load();
                          await loaded;
                        }
                        if (video.readyState < HTMLMediaElement.HAVE_CURRENT_DATA) {
                          await waitFor(video, ['loadeddata', 'error']);
                        }
                        if (video.readyState >= HTMLMediaElement.HAVE_CURRENT_DATA &&
                            Number.isFinite(video.duration)) {
                          const frameTime = Math.min(0.5, Math.max(0, video.duration - 0.05));
                          try {
                            await video.play();
                            if (video.currentTime < frameTime) video.currentTime = frameTime;
                            const startedAt = Date.now();
                            while (video.currentTime < frameTime || Date.now() - startedAt < 250) {
                              if (Date.now() - startedAt > 3000) break;
                              await new Promise(resolve => setTimeout(resolve, 50));
                            }
                          } catch (_error) {}
                          video.pause();
                          await new Promise(resolve => requestAnimationFrame(() =>
                            requestAnimationFrame(resolve)
                          ));

                          if (video.videoWidth > 0 && video.videoHeight > 0) {
                            const canvas = document.createElement('canvas');
                            canvas.width = video.videoWidth;
                            canvas.height = video.videoHeight;
                            canvas.getContext('2d').drawImage(video, 0, 0);
                            const frame = document.createElement('img');
                            const style = getComputedStyle(video);
                            frame.src = canvas.toDataURL('image/png');
                            frame.alt = video.getAttribute('aria-label') || 'Video frame';
                            frame.className = 'pdf-video-frame';
                            frame.style.cssText = [
                              `display:${style.display}`,
                              `position:${style.position}`,
                              `top:${style.top}`,
                              `right:${style.right}`,
                              `bottom:${style.bottom}`,
                              `left:${style.left}`,
                              `height:${style.height}`,
                              `width:${style.width}`,
                              `max-height:${style.maxHeight}`,
                              `max-width:${style.maxWidth}`,
                              `object-fit:${style.objectFit}`,
                              `z-index:${style.zIndex}`
                            ].join(';');
                            video.replaceWith(frame);
                            await frame.decode().catch(() => {});
                          }
                        }
                      }
                    }"""
                )
                await page.emulate_media(media="print")
                await page.wait_for_function(
                    "document.querySelectorAll('.reveal .slides .pdf-page').length > 0",
                    timeout=10_000,
                )
                page_count = await page.evaluate(
                    "document.querySelectorAll('.reveal .slides .pdf-page').length"
                )
                if fair_risk_image:
                    await page.evaluate(
                        """({ dataUrl, width, height }) => {
                          const slide = document.querySelector('#fair-risk-slide');
                          if (!slide) return;
                          const image = document.createElement('img');
                          image.alt = 'Completed FAIR analytical data processing diagram';
                          image.src = dataUrl;
                          image.style.cssText = `position:absolute;top:0;left:0;width:${width}px;height:${height}px;max-width:none;max-height:none;object-fit:fill;z-index:10`;
                          slide.replaceChildren(image);
                        }""",
                        {"dataUrl": fair_risk_image, "width": width, "height": height},
                    )
                    await page.wait_for_function(
                        "document.querySelector('#fair-risk-slide > img')?.complete",
                        timeout=10_000,
                    )
                await page.evaluate(
                    """() => {
                      document.querySelectorAll('.reveal .slides .pdf-page')
                        .forEach((pdfPage, index) => {
                          const number = pdfPage.querySelector('.slide-footer .number');
                          if (number) number.textContent = String(index + 1);
                        });
                    }"""
                )

                await page.pdf(
                    path=str(output_path),
                    width=f"{width}px",
                    height=f"{height}px",
                    margin={"top": "0", "right": "0", "bottom": "0", "left": "0"},
                    print_background=True,
                    prefer_css_page_size=False,
                    display_header_footer=False,
                )
            finally:
                await browser.close()

    if page_errors:
        print("The presentation reported browser errors while rendering:", file=sys.stderr)
        for error in page_errors:
            print(f"  {error}", file=sys.stderr)

    return page_count


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Export a Reveal.js index.html presentation to a one-slide-per-page PDF."
    )
    parser.add_argument(
        "index_html",
        type=Path,
        help="Path to the presentation's index.html file",
    )
    parser.add_argument(
        "output_pdf",
        type=Path,
        nargs="?",
        help="Where to save the PDF (defaults to index.html's folder and name)",
    )
    args = parser.parse_args()

    html_path = args.index_html.resolve()
    if not html_path.is_file():
        parser.error(f"HTML file not found: {html_path}")

    output_path = (
        args.output_pdf.resolve()
        if args.output_pdf
        else html_path.with_suffix(".pdf")
    )

    try:
        slide_count = asyncio.run(export_pdf(html_path, output_path))
    except Exception as error:
        print(f"PDF export failed: {error}", file=sys.stderr)
        return 1

    print(f"Exported {slide_count} slides to {output_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
