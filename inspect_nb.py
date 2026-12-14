import json

with open('VentriCal_Kaggle_Training.ipynb', 'r', encoding='utf-8') as f:
    nb = json.load(f)

for i, cell in enumerate(nb['cells']):
    src = ''.join(cell['source'])
    print(f"=== CELL {i} ({cell['cell_type']}) ===")
    lines = src.split('\n')
    for line in lines[:5]:
        print("  ", line.encode('ascii', errors='replace').decode('ascii'))
    
    # Check for keywords
    for kw in ['film', 'attention', 'supervision', 'convblock', 'ventricalnet', 'cat']:
        if kw in src.lower():
            print(f"   [FOUND KEYWORD: {kw}]")
