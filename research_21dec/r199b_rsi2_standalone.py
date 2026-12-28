import numpy as np, pandas as pd
df = pd.read_csv("/home/claude/csv_clean/q2_ohlcv.csv").sort_values(["symbol","trade_date"])
rows=[]
for s,d in df.groupby("symbol"):
    if len(d)<300: continue
    o,h,l,c,v=(d[k].values.astype(float) for k in ("adj_open","adj_high","adj_low","adj_close","volume"))
    dt=d.trade_date.values
    s5=pd.Series(c).rolling(5).mean().values; s200=pd.Series(c).rolling(200).mean().values
    dlt=np.diff(c,prepend=c[0]); g=pd.Series(np.where(dlt>0,dlt,0.)).ewm(alpha=.5,adjust=False).mean().values; ls=pd.Series(np.where(dlt<0,-dlt,0.)).ewm(alpha=.5,adjust=False).mean().values
    r2=100-100/(1+g/np.where(ls>0,ls,1e-12)); tv=pd.Series(c*v/1e7).rolling(20).median().values
    free=0
    for t in range(260,len(c)-2):
        if t<free or not(tv[t]>=50) or not(c[t]>s200[t] and c[t]<s5[t] and r2[t]<5): continue
        q=t+1
        while q<len(c)-1 and q-t<20 and not(c[q]>s5[q]): q+=1
        free=q+1
        rows.append(dict(symbol=s,date=dt[t],year=int(dt[t][:4]),close_entry=c[q]/c[t]-1-0.005,open_entry=c[q]/o[t+1]-1-0.005 if q>t+1 or True else np.nan,
                         gap=o[t+1]/c[t]-1,held=q-t,same_day_exit=(q==t+1)))
d=pd.DataFrame(rows)
for col in ("close_entry","open_entry"):
    g=d[col]; print(col, len(d), "mean %", round(100*g.mean(),3), "win", round((g>0).mean(),2), "ex23", round(100*d[d.year!=2023][col].mean(),3), "2024-26", round(100*d[d.year>=2024][col].mean(),3), "by year", (100*d.groupby('year')[col].mean()).round(2).to_dict())
print("mean overnight gap %", round(100*d.gap.mean(),3), " exits on day 1:", round(d.same_day_exit.mean(),2))
rng=np.random.default_rng(4)
for col in ("close_entry","open_entry"):
    x=100*d[col].values; b=rng.choice(x,(2000,len(x))).mean(1); r=100*d[d.year>=2024][col].values; br=rng.choice(r,(2000,len(r))).mean(1)
    print(col,"CI all",np.round(np.percentile(b,[2.5,97.5]),3),"CI 2024-26",np.round(np.percentile(br,[2.5,97.5]),3),"n2426",len(r))
