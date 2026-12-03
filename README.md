# 無人機飛行前簡報與拍攝後搜索規劃

實驗方選定場地後，工具一次產生 **Phase 1 航線圖**和**逐航點拍照表**。廠商先在圖上確認實驗區與飛行順序，再按表中航點編號查看座標、鏡頭方向與拍照張數。

**先看交付格式**　這組虛構座標示範一個矩形場地。由東側的 P1-01 開始，沿第一條航帶向北，在 P1-01、P1-02、P1-03 各垂直向下拍一張，再移往下一條航帶向南飛。 [範例航線圖](examples/format-only/phase1/route.geojson) · [範例拍照表](examples/format-only/phase1/waypoints.csv)

## 第一趟照片回來後

執行本機的 Phase 2 工具，用 TCD 與 GP 產生樹冠熱圖。圈選並確認搜索範圍後即可取得第二趟航點表。 [Phase 2 操作與拍攝紀錄格式](PHASE2.md)

## 選實驗區並產生 Phase 1

使用 Python 3.8 以上版本，在專案目錄執行下列指令。Windows 可把 `python3` 改為 `py -3`。

```sh
python3 brief.py area
```

輸入場地名稱，再沿邊界順序輸入至少三組「緯度, 經度」。最後留空按 Enter，航點和拍照指示會一起產生。如果已在 GIS 地圖上圈好場地，可直接匯入 WGS84 GeoJSON 單一多邊形的外邊界。

```sh
python3 brief.py area --name "場地名稱" --polygon boundary.geojson
```

| 產出檔案 | 廠商可確認的內容 |
| --- | --- |
| `briefings/000-area.geojson` | 場地名稱和實驗邊界 |
| `briefings/phase1/route.geojson` | 全部航點和連線。點選標記可見順序和動作 |
| `briefings/phase1/waypoints.csv` | 按飛行順序排列的緯經度、航帶、動作、鏡頭方向和張數 |

## 航線和拍照規則

- **飛行順序**從最東側航帶往北開始，相鄰航帶交替向南、向北。預設把場地東西寬度等分成三帶，在各帶中心安排航線。
- **拍照**採用定點指示。每段連續位於區內的航帶預設分成三等份，各在中點安排一個拍攝航點。到點後，鏡頭垂直向下拍一張。
- **轉場**按順序飛往下一個拍攝點。凹形場地若需要沿邊界繞行，額外航點會標為「通過」，張數為 0。
- 航帶數和每段拍攝點數可在選地時指定，例如 `python3 brief.py area --lanes 3 --photos 5`。計數用於規劃拍攝位置。實際影像重疊率、飛行高度、速度和起降位置由實驗方與廠商依場地及機型確認。

## 分享及重看

把場地與 `phase1` 資料夾一起提交到這個私人儲存庫，再把地圖或 CSV 的 GitHub 連結給有讀取權限的廠商。廠商可以直接在 GitHub 看圖、讀表。 [正式場次資料夾](briefings/)

```sh
git add -- briefings/000-area.geojson briefings/phase1/
git commit -m "加入本次實驗區與 Phase 1 拍照航線"
git push
```

本機執行 `python3 brief.py show phase1` 可列出完整航點和拍照指示。早期版本已建立的實驗區，執行 `python3 brief.py phase1` 即可補產生兩個檔案。要保留不同場次或配置，可在子指令前加上 `--folder briefings/場次名稱`。

原本的 `add` 與 `show 步驟編號` 可繼續用來記錄手動補充的航點。執行 `python3 -m unittest discover -s tests -v` 可驗證工具。
