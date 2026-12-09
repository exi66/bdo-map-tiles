# bdo-map-tiles

Тайлы карты мира Black Desert Online для [bdo-sieges](https://github.com/exi66/bdo-sieges), собранные из файлов клиента игры (радарные картинки `rader_X_Y.dds`). Хостятся на GitHub Pages из ветки `gh-pages`:

```
https://exi66.github.io/bdo-map-tiles/{z}/{x}_{y}.webp
```

Зумы 1–7, `version.json` — версия клиента, из которого собрано. Зум 7 — родное разрешение радара (100 игровых единиц на пиксель), глубже деталей в клиенте нет: для зума 8 карта растягивает зум 7 сама (`maxNativeZoom: 7`).

## Как обновить после патча

Нужны Python 3.10+ и установленная игра (файлы только читаются):

```sh
pip install -r requirements.txt
python build.py --paz "C:/Pearlabyss/BlackDesert/Paz" --publish
```

Это всё: скрипт читает `pad00000.meta` и PAZ-архивы сам (`bdopaz.py` — ICE-шифр, распаковка, список файлов), достаёт радарные картинки, режет их на тайлы в `tiles/` (около 8,5 тыс. файлов, 140 МБ, ~1 минута) и с `--publish` принудительно пушит их в ветку `gh-pages` (история тайлов не хранится). Без `--publish` ничего не отправляется — можно проверить `tiles/` локально.

Если после патча формат изменился и скрипт падает на чтении, смотрите `bdopaz.py`; за референсом — [BDO-PAZ-Browser](https://github.com/iSayZes/BDO-PAZ-Browser), там форматы описаны подробно.

## Сетка

Тайл зума 7 — это 2 × 2 сектора радара: сектор `(sx, sy)` лежит в тайле `x = (sx + 134) // 2`, `y = (140 − sy) // 2`. Смещение измерено по тайлам nodewar.gg, поэтому константы проекции в bdo-sieges (`src/lib/map/coordinates.ts`) не менялись и ноды, регионы и сохранённые метки совпадают с картой. Секторы с заглушками из `HIDDEN_SECTORS` и пустые рисуются морем.

## Благодарности и права

Алгоритмы PAZ и список скрытых секторов — из [iSayZes/BDO-PAZ-Browser](https://github.com/iSayZes/BDO-PAZ-Browser) (MIT), который опирается на [kukdh1/PAZ-Unpacker](https://github.com/kukdh1/PAZ-Unpacker). Код — [MIT](LICENSE). Картинки (тайлы) — ресурсы игры, © Pearl Abyss; репозиторий — неофициальный инструмент для фанатского проекта.
