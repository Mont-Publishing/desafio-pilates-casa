"""Descriptografa o campo q do __NEXT_DATA__ de páginas Inlead. Uso: inlead_dec.py pagina.html saida.json"""
import json, re, subprocess, sys
O="ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789"
I=[0,3,1,5]; L=[1,2,3,1]; S=[0,7,13,31]; U=[1,-1,1,-1]
def parte(e,t):
    n=I[t]; r=e[n:n+8]; a=int(r[0],36); c=int(r[1],36); d=int(r[2:4],36); g=sum(ord(x) for x in r[4:8])
    f=d+a*c+(g%5+2); p=e[n+8:n+8+f]; m=""
    for k in range(a):
        pos=d+(k if U[t]>0 else a-1-k)*c; rr=(g+k*L[t]+S[t])%62
        m+=O[((O.index(p[pos])-rr)%62+62)%62]
    return e[n+8+f:], m
h=open(sys.argv[1],encoding='utf-8').read()
q=json.loads(re.search(r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>',h,re.S).group(1))['props']['pageProps']['q']
conteudo,chave=parte(q[1:], ord(q[0])%4)
r=subprocess.run(['openssl','enc','-d','-aes-256-cbc','-md','md5','-a','-A','-pass','pass:'+chave],input=conteudo.encode(),capture_output=True,check=True)
d=json.loads(r.stdout); json.dump(d,open(sys.argv[2],'w'),ensure_ascii=False,indent=1); print(sys.argv[2], d.get('title'), len(d.get('steps',[])),'etapas')
