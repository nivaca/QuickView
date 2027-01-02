# QuickView 1.4.1: descripción

## Análisis

QuickView es un visor rápido de archivos para KDE Plasma, a la manera de Quick Look en macOS: se selecciona un archivo en Dolphin, se pulsa la barra espaciadora y un panel lo muestra de inmediato, sea lo que sea (una foto, un PDF, un documento de Word, un libro EPUB, un video, código fuente, un archivo comprimido, una fuente tipográfica); otra pulsación lo cierra. Mustapha Alioglou escribió las primeras versiones entre junio y octubre de 2026. Nicolas Vaughan hizo una bifurcación (fork) en noviembre de 2026, que es el programa aquí descrito y que llegó a la versión 1.0 el 19 de noviembre de 2026. QuickView es software libre, bajo la Licencia Pública General de GNU, versión 3 o posterior.

Los requisitos venían de la costumbre de Quick Look. El panel tenía que aparecer en una fracción de segundo, sin abrir ningún programa, y desaparecer con la misma tecla. Tenía que servir para casi todo lo que hay en una carpeta, y mostrar cada cosa como es: las páginas de un PDF (con sus comentarios) o de un documento de oficina con su aspecto real, el código con colores, un libro con su tabla de contenido. Con varios archivos seleccionados, las flechas debían recorrerlos, y una cuadrícula mostrarlos todos a la vez; Re Pág y Av Pág, desplazar un documento largo una pantalla. El texto de las páginas tenía que poder seleccionarse y copiarse, y la vista ampliarse con el teclado o la rueda del ratón. Un botón, **More info…**, debía mostrar además lo que dicen del archivo las herramientas del sistema (sus metadatos, su versión, sus derechos).

Había un requisito menos visible y más importante. Un visor que abre de un vistazo cualquier archivo que llegue al disco (un adjunto, una descarga) es una superficie de ataque: un PDF o una imagen hechos para explotar un error de su decodificador no deben poder comprometer la sesión del usuario. De ahí que ningún archivo se lea en el proceso principal.

Por último, en Plasma tenía que funcionar sin configuración: instalar el paquete debía bastar para que la barra espaciadora abriera la vista previa en Dolphin, sin pisar ningún atajo que el usuario hubiera elegido.

## Diseño

El programa tiene tres partes. Un cliente pequeño, escrito en Rust, recibe de Dolphin la ruta del archivo y se la pasa por un socket Unix a un demonio en Python (PySide6), que mantiene Qt cargado y dibuja el panel. El demonio no analiza ningún archivo: abre cada uno una sola vez y entrega su descriptor a un proceso trabajador (worker) que corre dentro de una jaula de bubblewrap, sin red, sin la carpeta personal y con el sistema en solo lectura. El trabajador decodifica el archivo y devuelve píxeles o texto, y el demonio revisa todo lo que recibe antes de usarlo, como si viniera de un desconocido, porque el trabajador es el proceso que acaba de leer un archivo quizá hostil.

El panel es una ventana hecha de piezas (mixins), una por tipo de vista: `view_image.py`, `view_document.py` (páginas de PDF, libros y Markdown), `view_office.py`, `view_text.py`, `view_media.py`, `view_selection.py` (la selección de texto), `view_zoom.py` y `view_index.py` (la cuadrícula). Los decodificadores están en el paquete `renderers/`, y `worker.py` reúne en una tabla las operaciones que un trabajador sabe hacer. `sandbox.py` lanza la jaula y reparte los trabajos.

Las páginas ya dibujadas se guardan en una caché en disco, con el archivo, su fecha y su tamaño como clave, y las imágenes decodificadas en una caché en memoria. El demonio lo arranca systemd con la primera pulsación, mediante un socket siempre abierto, y puede salir cuando lleva un rato sin uso; la configuración vive en `~/.config/quickview/quickview.conf` y se aplica en cuanto se guarda.

Para Dolphin hay dos piezas más. `dolphin_shortcut.py` escribe el atajo en la copia de la configuración de Dolphin del usuario, y `dolphin_watch.py` es un servicio pequeño que avisa cuando Dolphin lo pierde. El aviso es una notificación crítica, que Plasma deja en pantalla hasta que se responde; si el atajo vuelve a perderse mientras espera, se reemplaza por uno nuevo (hasta la versión 1.0.1, el vigilante callaba mientras hubiera un aviso sin responder en el historial).

### Las fuentes y “More info…”

Una fuente (`ttf`, `otf`, `ttc`) se ve como un libro: páginas con su nombre, el alfabeto, una línea de muestra de 12 a 96 píxeles, un párrafo, sus otras escrituras y la rejilla de sus glifos (`renderers/fonts.py`). El trabajador la carga de los bytes del archivo con `QRawFont`, nunca por su nombre de familia, que podría dar una fuente instalada que se llame igual, y dibuja los glifos por sus contornos, porque Qt no dibuja una fuente cargada así por encima de 64 píxeles; los rellena con la regla no nula de TrueType, pues con la par-impar, la de Qt por omisión, los cruces de trazos de una fuente variable quedaban en blanco (corregido en la 1.3.1). Las letras van sin componer: el árabe o las escrituras índicas se ven solo en la rejilla.

**More info…** muestra, como texto, lo que dice del archivo `pdfinfo`, `exiftool`, `ffprobe`, `otfinfo -i` o `exiv2`, según una tabla fija por tipo de vista (`renderers/info.py`). Las herramientas leen archivos que no son de fiar, así que corren en la jaula, sobre el descriptor; el trabajo elige una fila de la tabla y nunca nombra un programa. El `otfinfo` de TeX Live, fuera de `/usr`, se monta en la jaula solo para lectura, y también el caché del cargador, `/etc/ld.so.cache`. Un archivo se abre siempre en su vista previa.

Un SVG no tiene píxeles propios, así que se dibuja al tamaño en que se va a ver: uno pequeño se amplía hasta 512 píxeles de lado, y con el zoom o en una pantalla HiDPI la jaula lo dibuja de nuevo. Si casi todo el dibujo se confunde con el panel, lleva detrás un fondo del tono contrario (`view_image.py`). Si no se puede dibujar, se muestra su código.

Un `.xls` se reconoce por su contenido, pues muchos programas guardan otra cosa con ese nombre: LibreOffice convierte los libros binarios, el XML de Excel 2003 y las tablas HTML, y el trabajador lee el texto separado por tabuladores, comas o puntos y comas (`renderers/sheets.py`).

## Implementación

Está escrito en Python 3.15 o posterior, con PySide6 (Qt 6, LGPL 3.0), cuyo módulo QtPdf dibuja los PDF con PDFium; Pygments colorea el código, y el cliente rápido está en Rust, con solo su biblioteca estándar. La lista completa del software libre que usa, con sus licencias, está en `docs/THIRD-PARTY.md`. El repositorio tiene 120 archivos y unas 29 400 líneas, de las cuales unas 10 800 son pruebas.

### La jaula y lo que sale de ella

Cada trabajo abre el archivo sin bloquearse y rechaza lo que no sea un archivo regular, porque una tubería con nombre (FIFO) llamada `a.txt` esperaría para siempre a quien escriba en ella. Las páginas vuelven como PNG o JPEG, y el demonio solo decodifica esos dos formatos, nombrándolos: la detección automática de Qt habría entregado un PDF disfrazado de miniatura a PDFium dentro del proceso principal. LibreOffice, que da la maquetación exacta de los documentos de oficina, corre dentro de la jaula, también en su versión Flatpak, con una segunda caja anidada.

### Seleccionar texto

Las páginas son imágenes, así que para seleccionar texto hay que saber dónde está cada palabra. En los PDF lo dice `pdftotext -bbox-layout`, de Poppler, en la jaula, unos 25 milisegundos por página; en Markdown, los libros y los documentos de oficina, el trabajador vuelve a maquetar el texto con el mismo ancho y la misma fuente con que se dibujó, o lee el PDF que LibreOffice hizo de él. El demonio verifica cada caja y cada desplazamiento (`text_select.py`).

### El atajo de Dolphin

Dolphin 26.08 olvida los atajos de los menús de servicio en sus ventanas abiertas cada vez que se aplican sus ajustes, aunque no cambien. La corrección llegará con Dolphin 26.12. Mientras tanto, QuickView devuelve la barra espaciadora al iniciar sesión y escucha en el bus de sesión las dos señales con que Dolphin anuncia esos momentos, para ofrecer reiniciarlo con una notificación.

### Los comentarios

Los comentarios que se añaden a un PDF (un resaltado, un rectángulo, una nota, un cuadro de texto) no forman parte de la página: el PDF los guarda aparte, como anotaciones, cada una con su propio dibujo, hasta que alguien los aplana. QtPdf solo dibuja las anotaciones si se le pide con una bandera, y hasta la versión 1.0.4 QuickView no la pedía, así que esos comentarios no aparecían. Ahora la pide por omisión. Las notas se ven solo como su icono: su texto está en una ventana emergente que el visor no abre.

Los documentos de texto (`docx`, `odt`, `doc`, `rtf`) se muestran por medio del PDF que LibreOffice hace de ellos en la jaula. Para que traigan sus comentarios, QuickView le pide el filtro `writer_pdf_Export` con la opción `ExportNotesInMargin`: cada comentario queda en el margen, con su autor y su fecha, y la página sale algo más pequeña para dejarle sitio. La opción `ExportNotes` va apagada, porque añadía una nota al PDF que se veía como un icono sobre el texto. El texto seleccionable sale de la misma conversión.

Un solo ajuste, `show_comments` (**Show comments in PDFs and documents** en la ventana de ajustes), gobierna las dos clases de documento; hasta la versión 1.1.1 se llamaba `pdf_annotations` y valía solo para los PDF, y ese nombre se sigue leyendo. El trabajador recibe el ajuste con cada trabajo, y las páginas con comentarios se guardan en la caché con otra clave que las que no los tienen.

### La página web

Las páginas HTML se muestran con Qt WebEngine, que las dibuja con Qt Quick, y eso pide dos cuidados. El filtro de eventos del zoom (Ctrl y la rueda) va en los widgets de la ventana, no en toda la aplicación: PySide envuelve en Python cada objeto cuyos eventos pasan por un filtro así, y al envolver los objetos internos de Qt Quick se caía. Y la sombra del panel, un `QGraphicsDropShadowEffect`, se apaga mientras se ve una página, porque el efecto compone una imagen del panel en la que falta el dibujo de Qt Quick, y la página salía en blanco. Ambos fallos se corrigieron en la versión 1.0.4.

## Validación

Hay 708 pruebas automáticas, en 45 archivos, que corren sin pantalla (las de Qt usan la plataforma `offscreen`); GitHub Actions las corre con cada push. `tools/test.py` corre cada archivo en un proceso propio, todos a la vez, de modo que la suite tarda lo que su archivo más lento, unos veinte segundos. Cubren el enrutamiento de cada tipo de archivo, los decodificadores, la jaula y la verificación de lo que devuelve, la caché, la configuración, las páginas de las fuentes y las herramientas de **More info…** (cada una arrancada en la jaula real), los comentarios de los PDF y de los documentos, la selección de texto, el zoom, la cuadrícula, el atajo de Dolphin y su vigilante, la instalación desde el código, el paquete, el guion de publicación y la firma de una versión, esta con una clave hecha en la prueba y nunca con la del autor. Las pruebas del vigilante usan sustitutos y no envían nada al bus de sesión real, donde un vigilante instalado las oiría; las de LibreOffice se saltan donde no está instalado.

Varias pruebas reproducen fallos encontrados en una revisión completa del código antes de la versión 1.0: la miniatura falsa de una presentación, la tubería con nombre que congelaba el demonio, los nombres de archivo que no son UTF-8, una búsqueda lenta que pintaba sus resultados en el documento siguiente y respuestas malformadas del trabajador. Se comprobó, además, que esas pruebas fallaban con el código anterior. La vista HTML se revisó con capturas de la pantalla real, porque una imagen dibujada por Qt puede mostrar una página que la pantalla no muestra.

Las operaciones nuevas del trabajador se probaron dentro de la jaula real, con LibreOffice y sin él. Los comentarios de los PDF se probaron con un PDF escrito a mano, cuya única marca es un cuadrado rojo guardado como anotación, y comparando página por página un grupo de PDF con comentarios de todas las clases, dibujados con la bandera y sin ella. Los de los documentos de texto, con un `odt` y un `docx` escritos a mano, de una frase con un comentario, convertidos por LibreOffice con el margen y sin él, también dentro de la jaula real. Las vistas se revisaron a ojo, guardando imágenes del panel dibujado fuera de pantalla. El diagnóstico del atajo perdido salió de leer el código fuente de Dolphin, y el vigilante se probó contra un Dolphin en marcha sin cerrarlo. Cuando los guiones de instalación pasaron del shell a Python, los viejos y los nuevos se corrieron uno tras otro en las mismas carpetas temporales, con sustitutos de systemctl, pkill, rustc y pip, en seis casos (también en una carpeta con `|`, `&` y `%` en el nombre); `diff -r` no encontró ninguna diferencia en los archivos escritos.

### Auditoría de seguridad

Después de la 1.2.3 el código entero se leyó otra vez, ahora como lo leería quien quiere abusar de él: el autor de un documento o de un nombre de archivo, otra cuenta de la máquina, alguien en el camino de una publicación. Lo más grave estaba en el demonio: el título del panel tomaba un nombre con `<img src=…>` por texto enriquecido y leía y decodificaba, fuera de la jaula, la imagen que nombraba; lo mismo las descripciones del índice lateral. Ahora son texto llano, y la miniatura de un documento de oficina llega decodificada y vuelta a codificar por el trabajador. Hubo además arreglos menores, cada uno con una prueba que falla con el código anterior: Qt ya no lee opciones de la línea de comandos, la caché y los registros son `0700` y `0600`, el enchufe nunca va a `/tmp`, la vista HTML no entrega enlaces `smb:` al escritorio, y la publicación comprueba el árbol antes y después de construir y compara la clave publicada con la propia. Las vistas tocadas se revisaron en una pantalla Xvfb propia, por sus píxeles.

## Plataforma

Funciona en Linux con KDE Plasma 6 y Dolphin; el paquete RPM es para Fedora 45 y Rawhide (x86_64), y en otras distribuciones se instala desde el código con `install.py`. Necesita Python 3.15 o posterior, PySide6, Pygments, bubblewrap y systemd en modo usuario; sin systemd, el demonio arranca con la sesión gráfica. Son opcionales Poppler (`pdftotext`), para seleccionar texto más rápido en los PDF; LibreOffice, del sistema o de Flathub, para la maquetación exacta de los documentos de oficina; Rust, para compilar el cliente rápido, `bsdtar`, `7z` o `unrar`, para listar los archivos comprimidos que no son zip ni tar, y `pdfinfo`, `exiftool`, `ffprobe`, `otfinfo` o `exiv2`, para **More info…**.

No necesita internet. La jaula no tiene red, y el visor no hace ninguna petición fuera del equipo; las páginas HTML se muestran con JavaScript desactivado y sin cargar nada de fuera.

## Ambiente

Fue desarrollado en Fedora Linux 45 con KDE Plasma, Dolphin 26.08 y Python 3.15. El código se gestiona con git y se publica en GitHub (https://github.com/nivaca/QuickView); el proyecto original de Mustapha Alioglou está en https://github.com/MustaphaAlioglou/QuickView. Cada versión se compila primero en Copr (si allí falla, no se publica nada) y luego se publica en GitHub con los RPM firmados con la clave de Nicolas Vaughan, la clave pública y un archivo Zip del programa. Cada archivo publicado lleva además su firma aparte (`.asc`), junto con las sumas `SHA256SUMS` y su firma, y la etiqueta de la versión va firmada; `packaging/sign_release.py` comprueba cada firma con solo la clave publicada antes de que nada salga de la máquina.

En Fedora se instala con `sudo dnf copr enable nivaca/quickview` y `sudo dnf install quickview`; después, la barra espaciadora abre la vista previa en Dolphin (si Dolphin estaba abierto, hay que reiniciarlo). En otras distribuciones se descomprime el Zip o se clona el repositorio y se ejecuta `./install.py`; `./uninstall.py` (o `./install.py --uninstall`) lo deshace, atajo de Dolphin incluido, y con `--purge` borra también los ajustes y el virtualenv. Hasta la versión 1.2.0 esos guiones eran de shell (`install.sh` y `uninstall.sh`); los de Python tienen las mismas opciones y escriben los mismos archivos. Los ajustes están en `~/.config/quickview/quickview.conf`, que también edita la ventana de configuración (`quickview --settings`); esa ventana guarda aparte, en `.settings-tab`, la pestaña en que se cerró, para abrirse en ella la vez siguiente, la caché en `~/.cache/quickview/` y el registro en `~/.local/share/quickview/`.

Para escribir a su autor: nicolasvaughan@proton.me.
