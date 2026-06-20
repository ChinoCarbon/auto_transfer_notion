import pandas as pd
import json

# ---------- 1. 读取 Excel ----------
excel_path = "allcoins.xlsx"
df_excel = pd.read_excel(excel_path, header=None)
coins_from_excel = df_excel.iloc[:, 1].astype(str).str.strip().tolist()  # 第二列

# ---------- 2. 读取 JSON ----------
json_path = "coins.json"
with open(json_path, "r", encoding="utf-8") as f:
    data = json.load(f)

df_json = pd.DataFrame(data)

# ---------- 3. 标准化 coin 名称（忽略大小写） ----------
df_json["coin_lower"] = df_json["coin"].str.lower()
coins_lower = [c.lower() for c in coins_from_excel]

# ---------- 4. 分类 ----------
# 两边都有的
df_both = df_json[df_json["coin_lower"].isin(coins_lower)].copy()
df_both = df_both.drop(columns=["coin_lower"])

# 仅在 Excel 有的
coins_only_excel = [c for c in coins_from_excel if c.lower() not in set(df_json["coin_lower"])]
df_only_excel = pd.DataFrame({"coin": coins_only_excel})

# ---------- 5. 合并 ----------
result = pd.concat([df_both, df_only_excel], ignore_index=True)

# ---------- 6. 导出 ----------
result.to_excel("merged_coins.xlsx", index=False)

print("✅ 处理完成，结果已保存到 merged_coins.xlsx")
print(f"共有 {len(df_both)} 个匹配项（两边都有），{len(df_only_excel)} 个仅 Excel 中存在的币。")
