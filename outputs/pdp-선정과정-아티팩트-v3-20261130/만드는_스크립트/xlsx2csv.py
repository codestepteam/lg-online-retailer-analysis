import sys,csv,glob
from openpyxl import load_workbook
src=glob.glob(sys.argv[1])[0]
wb=load_workbook(src,read_only=True)
print(wb.sheetnames)
ws=wb[wb.sheetnames[0]]
n=0
with open(sys.argv[2],'w',encoding='utf-8',newline='') as f:
    w=csv.writer(f)
    for row in ws.iter_rows(values_only=True):
        w.writerow(['' if v is None else str(v) for v in row]); n+=1
print(n,'rows incl header')
