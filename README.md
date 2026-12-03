# 無人機飛行前簡報

這個儲存庫用來讓實驗方逐步告訴廠商預定怎麼飛。實驗方先分享場地範圍，再依討論進度分享航點。每份地圖保留到該步為止的所有航點、飛行順序及各點的動作。

## 廠商怎麼看

打開 [本次實驗的地圖資料夾](briefings/)，或直接打開實驗方提供的步驟連結。用 GitHub 即可看圖，電腦上無須安裝工具。

| 打開哪個檔案 | 要確認什麼 |
| --- | --- |
| `000-area.geojson` | 實驗區名稱、邊界與所在位置 |
| `001-waypoint.geojson` | 第一個航點在哪裡，到達時要做什麼 |
| `002-waypoint.geojson` 及後續步驟 | 從上一點飛到哪裡、飛行順序及此點的動作 |

點選圖上的航點可以查看「順序」和「動作」。從第 2 個航點開始，折線依編號連接各點。回到前一個檔案就能重看上一段。指定步驟的連結可以直接貼到會議或訊息中。 [GitHub 地圖預覽說明](https://docs.github.com/en/repositories/working-with-files/using-files/working-with-non-code-files#mapping-geojsontopojson-files-on-github)

## 實驗方怎麼新增資料

下載或 clone 專案後，在專案目錄開啟終端機。作者工具使用 Python 3.8 以上的標準函式庫。Windows 可將下列指令開頭的 `python3` 改為 `py -3`。

### 1. 選實驗區

```sh
python3 brief.py area
```

依提示輸入場地名稱，再沿邊界順序輸入至少三個角點。每行輸入一組十進位「緯度, 經度」，最後按空白 Enter 完成。工具會建立 `briefings/000-area.geojson`，第一張圖只有場地範圍。

如果已在 GIS 地圖上圈好場地，可以直接匯入單一 WGS84 Polygon 的外邊界。

```sh
python3 brief.py area --name "實驗區名稱" --polygon boundary.geojson
```

### 2. 一次給一個航點

```sh
python3 brief.py add
```

依提示輸入這一點的「緯度, 經度」，再輸入給飛手的動作說明。可以寫「抵達後停留，鏡頭轉向場地中央」。每執行一次，就多一份編號地圖。先前分享的檔案會保留原有內容。若這一步尚未決定動作，可以留白。

### 3. 在 GitHub 分享這一步

把想分享的步驟單獨加入一次 Git 提交。例如，第一個航點完成後，在已設定 GitHub 遠端的專案中執行下列指令。

```sh
git add -- briefings/001-waypoint.geojson
git commit -m "加入航點 1"
git push
```

第一次分享場地時，用相同方式提交 `briefings/000-area.geojson`。開啟 GitHub 上該步的檔案，即可複製連結給廠商。私人儲存庫的讀者需要該庫的讀取權限。

## 重看與測試

```sh
python3 brief.py show 0
python3 brief.py show 1
python3 -m unittest discover -s tests -v
```

`show` 省略編號時會列出最新一步。多場實驗可在子指令前加上 `--folder briefings/場次名稱`，同一場使用同一資料夾。工具產生供飛行前討論的 GeoJSON，航點位置與飛行動作由實驗方填寫。
