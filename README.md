<p align="center"><img src="linux/bongoparty.png" width="72" alt="BongoParty"></p>

# BongoParty

Питомцы на рабочем столе, которые реагируют на ввод. Собери своего из картинок или выбери Джейн, создай комнату и позови друзей.

**[Скачать для Linux и Windows](https://github.com/geometrybomb2/BongoParty/releases/latest)**

В интернет-комнату можно войти по приглашению, пока её создатель отсутствует. Участники остаются на связи после его выхода. Все участники должны использовать версию с новым протоколом интернет-комнат. Локальная комната работает, пока запущен её создатель.

Автозапуск включается в окне комнаты и по умолчанию выключен. На Linux используется стандартный каталог автозапуска XDG. В Hyprland должен быть настроен запуск XDG autostart при входе.

| Конструктор | Питомцы на Wayland |
| :---: | :---: |
| ![Конструктор со слоями Джейн](docs/constructor.png) | ![Два питомца в тестовом сеансе Sway](docs/wayland.png) |

### Linux · Hyprland и Arch

Скачай `BongoParty-Wayland-x86_64.AppImage`. AppImage содержит программу и модели, системные библиотеки устанавливаются через пакетный менеджер:

```bash
sudo pacman -S --needed gtk3 gtk-layer-shell webkit2gtk-4.1 python-gobject python-pillow python-cryptography python-paho-mqtt python-evdev
chmod +x BongoParty-Wayland-x86_64.AppImage
./BongoParty-Wayland-x86_64.AppImage
```

Если FUSE недоступен, запусти файл с `--appimage-extract-and-run`. Комната и конструктор открываются в окне BongoParty. В Hyprland питомец рисуется через Wayland layer-shell и следит за экранным курсором через `hyprctl`. Правый клик по плашке открывает настройки. Значок в Waybar появляется, если в панели включён модуль `tray`. В окне комнаты доступны игровой режим, блокировка перетаскивания, размер и прозрачность.

**Глобальные нажатия.** Явно укажи читаемые устройства, например:

```bash
ls -l /dev/input/by-id/
./BongoParty-Wayland-x86_64.AppImage \
  --input-device /dev/input/by-id/ИМЯ_КЛАВИАТУРЫ-event-kbd \
  --input-device /dev/input/by-id/ИМЯ_МЫШИ-event-mouse
```

Подставь свои пути. Приложение открывает только перечисленные устройства и только если у твоего пользователя уже есть право чтения. Для игры в комнате отправляются счётчик, положение курсора и номера сработавших эффектов. Текст ввода и коды клавиш не отправляются. Предпросмотр в конструкторе работает без доступа к устройствам. Подключение устройства пока задаётся при запуске.

**Live2D и стандартный кот.** Для них нужен дополнительный модуль. Если доступен Mesa/EGL, создай окружение с системным PyGObject:

```bash
sudo pacman -S --needed mesa libglvnd python-pip
python -m venv --system-site-packages ~/.local/share/BongoParty/live2d
~/.local/share/BongoParty/live2d/bin/python -m pip install live2d-py==1.1.1 pygame PyOpenGL
BONGOPARTY_PYTHON="$HOME/.local/share/BongoParty/live2d/bin/python" ./BongoParty-Wayland-x86_64.AppImage
```

Используй **Импорт Live2D…** или положи папку экспортированной модели в `~/.local/share/BongoParty/Модели/` (учитывается `XDG_DATA_HOME`). Для PNG-питомцев дополнение не требуется.

### Windows

Скачай `BongoParty-Windows-x64.zip`, распакуй всю папку и запусти `BongoParty.exe`. Свои модели можно положить в папку **Модели** рядом с программой. Стандартный кот и готовая Джейн рисуются на Rust. Поддерживаются комнаты и конструктор, совместимый с Linux.

### Собери своего питомца

В приложении выбери **Редактор → Конструктор питомца**. Загрузи **Пример Джейн** или начни **С нуля**. Редактор поддерживает до 32 слоёв, позиции и порядок, замену кадров, моргание, курсор и реакции на конкретную клавишу или кнопку мыши. Перемещения настраиваются ходом по двум осям и изгибом. Сохрани модель и выбери её при входе в комнату.

### Сборка и статус проверки

```bash
docker build -t bongoparty-wayland -f linux/Dockerfile .
docker run --rm -v "$PWD:/src" bongoparty-wayland sh /src/linux/build-appimage.sh
```

Исходники Windows — в `windows/`. Для PyInstaller сначала положи рядом со спецификацией собранные `party_worker.exe` и `sprite_worker.exe`. Исходник второго находится в `windows/rust-jane`. Для первого возьми закреплённый коммит [ayangweb/BongoCat](https://github.com/ayangweb/BongoCat), наложи патч из `windows/rust-cat` и добавь файлы из `new-files`. Собери на Windows `cargo build --release -p bongocat-overlay --bin party_worker`. Установи зависимости из `windows/requirements.txt`. Python-часть собирается из каталога `windows` командой `python -m PyInstaller BongoPartyConstructor.spec`.

Linux проверен в Sway на виртуальном экране с нативным Wayland: два питомца, локальная комната, пропуск кликов, сохранение счётчика, запуск AppImage и загрузка пресета. Стандартный Live2D-кот также проверен с дополнительным модулем. Физические устройства ввода, настоящий сеанс Hyprland, Waybar и FUSE-монтирование входят в публичный тест. Сейчас релиз предоставляет файлы для Linux x86-64 и Windows x64.

Сведения об исходных материалах и сторонних лицензиях находятся в [windows/notices](windows/notices/). Linux-адаптация использует [gtk-layer-shell](https://github.com/wmww/gtk-layer-shell) и [Hyprland IPC через hyprctl](https://wiki.hypr.land/configuring/core/advanced-configuration/using-hyprctl/).
