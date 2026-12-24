import pandas as pd, numpy as np
d=pd.read_csv('/home/claude/csv_clean/q2_ohlcv.csv',parse_dates=['trade_date']).rename(columns={'trade_date':'date'})
c=[x for x in d.columns]; 
cl='adj_close' if 'adj_close' in c else 'close'; hi='adj_high' if 'adj_high' in c else 'high'
d=d.sort_values(['symbol','date']); g=d.groupby('symbol')
d['ret']=g[cl].pct_change()
d['ma200']=g[cl].transform(lambda s:s.rolling(200).mean())
d['hh20']=g[hi].transform(lambda s:s.shift(1).rolling(20).max())
d['f10']=g[cl].transform(lambda s:s.shift(-10)/s-1)
d['f20']=g[cl].transform(lambda s:s.shift(-20)/s-1)
d['vol20']=g['ret'].transform(lambda s:s.rolling(20).std())
d['y']=d.date.dt.year
first=g.date.min().dt.year.value_counts().sort_index()
bo=d[(d[cl]>d.hh20)&(d[cl]>d.ma200)]
rows=[]
for y,x in d.groupby('y'):
    b=bo[bo.y==y]
    yr=x.groupby('symbol')[cl].agg(['first','last']); yr=(yr['last']/yr['first']-1)
    rows.append(dict(year=y,symbols=x.symbol.nunique(),new_listings=int(first.get(y,0)),
      median_stock_ret=round(yr.median()*100,1),pct_above_200=round((x[cl]>x.ma200)[x.ma200.notna()].mean()*100,1),
      all_f20=round(x.f20.mean()*100,2),breakout_f20=round(b.f20.mean()*100,2),
      breakout_edge_f20=round((b.f20.mean()-x[x[cl]>x.ma200].f20.mean())*100,2),
      bo_followthru10=round((b.f10>0.03).mean()*100,1),bo_fail10=round((b.f10<-0.03).mean()*100,1),
      daily_vol=round(x.vol20.median()*100,2),jumps_over20pct=int((x.ret.abs()>0.2).sum())))
print(pd.DataFrame(rows).to_string(index=False))
print()
d['h']=d.date.dt.year.astype(str)+np.where(d.date.dt.month<=6,'-H1','-H2')
bo=d[(d[cl]>d.hh20)&(d[cl]>d.ma200)]
r=[]
for h,x in d[d.y>=2023].groupby('h'):
    b=bo[bo.h==h]
    r.append(dict(half=h,pct_above_200=round((x[cl]>x.ma200).mean()*100,1),breakouts=len(b),bo_f20=round(b.f20.mean()*100,2),followthru=round((b.f10>0.03).mean()*100,1),fail=round((b.f10<-0.03).mean()*100,1)))
print(pd.DataFrame(r).to_string(index=False))
print(d.date.max())
