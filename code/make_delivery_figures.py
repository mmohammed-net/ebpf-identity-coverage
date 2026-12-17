import matplotlib; matplotlib.use("Agg")
import matplotlib.pyplot as plt, numpy as np, os, csv
OUT="."
plt.rcParams.update({"font.family":"serif","font.size":8,"axes.linewidth":0.8,"xtick.labelsize":7.5,"ytick.labelsize":7.5})
# delivery
cells=[("250m/2000",97.79,100,100),("250m/3000*",82.37,98.71,98.71),("100m/1000",87.65,100,100),("100m/2000",63.30,100,100),("100m/3000*",55.85,96.72,96.72)]
fig,ax=plt.subplots(figsize=(3.5,2.6)); x=[0,1,2]
for (lab,d,p,q),m,ls in zip(cells,["o","s","^","D","v"],["-","--","-","-","--"]):
 ax.plot(x,[d,p,q],marker=m,ls=ls,color="black",lw=1.2,ms=4,label=lab)
ax.set_xticks(x);ax.set_xticklabels(["Deadline","+5 s","Quiescence"]);ax.set_ylabel("Matched exec (%)");ax.set_ylim(50,103);ax.set_yticks([50,60,70,80,90,100]);ax.grid(axis="y",lw=0.4,alpha=.5);ax.spines[["top","right"]].set_visible(False)
ax.legend(loc="lower right",frameon=False,fontsize=6.5,ncol=2)
fig.tight_layout();fig.savefig(f"{OUT}/fig-delivery.pdf",bbox_inches="tight");fig.savefig(f"{OUT}/fig-delivery.png",dpi=300,bbox_inches="tight");plt.close()
with open(f"{OUT}/fig-delivery-data.csv","w",newline="") as f:
 w=csv.writer(f);w.writerow(["cell","deadline_pct","plus5_pct","quiescence_pct"]);w.writerows(cells)
# stage accounting
caps=["Uncapped","250m","100m"]; loss=[0,193,492]; missed=[0,565/3,1472/3]
fig,ax=plt.subplots(figsize=(3.5,2.4));x=np.arange(3);w=.36
ax.bar(x-w/2,loss,w,color="#333333",label="Exec loss vs confirmed")
ax.bar(x+w/2,missed,w,color="white",edgecolor="black",hatch="///",label="bpf_missed / 3")
for i,(a,b) in enumerate(zip(loss,missed)):
 ax.text(i-w/2,a+12,str(a),ha="center",fontsize=7);ax.text(i+w/2,b+12,f"{b:.0f}",ha="center",fontsize=7)
ax.set_xticks(x);ax.set_xticklabels(caps);ax.set_ylabel("Events per 60,000 confirmed");ax.set_ylim(0,600);ax.spines[["top","right"]].set_visible(False);ax.legend(frameon=False,fontsize=7,loc="upper left")
fig.tight_layout();fig.savefig(f"{OUT}/fig-stage-accounting.pdf",bbox_inches="tight");fig.savefig(f"{OUT}/fig-stage-accounting.png",dpi=300,bbox_inches="tight");plt.close()
with open(f"{OUT}/fig-stage-accounting-data.csv","w",newline="") as f:
 w=csv.writer(f);w.writerow(["cap","exec_loss","bpf_missed","bpf_missed_div3"]);w.writerows([["uncapped",0,0,0],["250m",193,565,188.33],["100m",492,1472,490.67]])
print("ok")
