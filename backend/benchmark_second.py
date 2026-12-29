"""A second labelled test set, built differently from ``benchmark.py`` on purpose.

Other cities and company names, keyboard slips instead of swapped letters, missing PINs, several phones and contact people per company,
desk addresses such as sales@, "M/s" and "& Co", "New X" beside "X", and companies with a single record. A matcher that only learned the
habits of the first set does badly here, which is the point. Labels are never shown to the matcher.
"""
from __future__ import annotations

import random
from typing import Any

from .gstin_utils import make_gstin

A="Meenakshi Thirumala Ganapati Raghavendra Durga Saraswati Hanuman Bajaj Mittal Goel Bansal Kothari Mehta Patel Shah Desai Jain Agarwal Khanna Malhotra Bhatia Chopra Kapoor Reddy Naidu Iyer Menon Pillai Kurian Thomas Fernandes DSouza Banerjee Mukherjee Ghosh Bose Dutta Mahapatra Swain Barua Himalaya Ganga Godavari Coastal National Universal Precision Modern Royal Supreme Global Apex Pioneer Unique Classic Excel Omega Sigma Delta Techno Micro Hitech Elite Prime Star Diamond Bluewave Greenfield Redstone Skyline Nextgen Futura Innova Quantum Cyber Robo Mecha Aero Agro Medi Edu".split()
B="Traders,Enterprises,Technologies,Tech Solutions,Systems,Machine Tools,Fabricators,Labs,Tools and Dies,Power Systems,Electricals,Scientific Works,Drones,Robotics,Automation Systems,Sensors,Instruments,Agencies,Innovations,Components,Institute of Technology,Engineering College,Polytechnic,Hydraulics,Plastics,CNC Works".split(',')
AB={"Technologies":["Tech","Technology","Techs"],"Enterprises":["Ent.","Enterprise","Entp"],"Systems":["Sys","System"],"Engineering College":["Engg College","Engg. Coll."],"Institute of Technology":["Inst of Tech","Instt. of Technology"],"Robotics":["Robotix","Robo"],"Electricals":["Elect.","Electrical"],"Fabricators":["Fab","Fabricator"],"Automation Systems":["Automation Sys","Automation"],"Instruments":["Instrument"],"Solutions":["Soln","Solution"]}
PL=[("Ahmedabad","24","380015 382445 380054"),("Coimbatore","33","641004 641021 641014"),("Kochi","32","682030 682020"),("Kolkata","19","700091 700016 700053"),("Indore","23","452010 453331"),("Nagpur","27","440010 440016"),("Mysuru","29","570016 570018"),("Jaipur","08","302022 302013"),("Ludhiana","03","141003 141010"),("Visakhapatnam","37","530012 530026")]
V={"Kochi":["Cochin"],"Kolkata":["Calcutta"],"Mysuru":["Mysore"],"Visakhapatnam":["Vizag"]}
KEY={c:"qwertyuiopasdfghjklzxcvbnm"[max(0,i-1)]+"qwertyuiopasdfghjklzxcvbnm"[min(25,i+1)] for i,c in enumerate("qwertyuiopasdfghjklzxcvbnm")}


def generate(seed: int, n: int = 1500) -> tuple[list[dict[str, Any]], dict[str, str], dict[str, str]]:
    R=random.Random(seed*7+3); recs=[];lab={};case={};k=0
    def ph(): return "+91"+R.choice("6789")+"".join(R.choice("0123456789") for _ in range(9))
    def nm(s):
        if R.random()<.3:
            for a,b in AB.items():
                if a in s: s=s.replace(a,R.choice(b)); break
        if R.random()<.18:
            i=R.randrange(0,len(s)-1); c=s[i].lower(); m=R.random()
            s=s[:i]+(R.choice(KEY[c]) if c in KEY and m<.5 else '' if m<.75 else s[i]*2)+s[i+1:]
        if R.random()<.07: s=s.replace(' ','',1)
        if R.random()<.08: s=s.replace(' and ',' & ')
        s=R.choice(["","","","M/s ","M/S. "])+s+R.choice([""," Pvt Ltd"," Private Limited"," Ltd"," LLP"," & Co"," (India) Pvt Ltd"," India"])
        return s.upper() if R.random()<.25 else s.lower() if R.random()<.05 else s
    people="rakesh suresh mahesh deepa kiran lata nisha amit sumit rohit neha pooja arun varun vinod ajith biju sanal tapan mitali".split()
    ag=[(ph(),"sales@"+x+".example") for x in("indiaparts","fastcart")]
    def comp(name,p,c,tax=True,dom=None,old=None,br=(),agent=None):
        nonlocal k; k+=1; e=f"C{k}"; case[e]=c
        pan="".join(R.choice("ABCDEFGHJKLMNPRSTUVWXYZ") for _ in range(3))+R.choice("CCFPT")+R.choice("ABCDGKMNPRSTV")+str(R.randint(1000,9999))+R.choice("ABCDEFGHJKLMNPQRSTUVWXYZ")
        phones=[ph() for _ in range(R.randint(1,3))]; pins=R.sample(p[2].split(),R.choice([1,1,2])); ppl=[R.choice(people)+R.choice(["",".",str(R.randint(1,99)),R.choice("abcdkmprs")]) for _ in range(R.randint(1,3))]
        for _ in range(R.choice([1,2,2,3,3,4,5,6,8,10])):
            s=R.choice(["CRM_MASTER","ERP_GST_INVOICE","ERP_GST_INVOICE","ERP_GST_INVOICE","WEB_RFQ","SUPPORT_TICKET"]); h=R.choice([p,*br]) if s=="ERP_GST_INVOICE" else p
            g=make_gstin(h[1],pan,"1") if tax and R.random()<(.8 if s=="ERP_GST_INVOICE" else .1) else None
            if g and R.random()<.05: g=g[:-1]+R.choice("ABCDEFG1234")
            r=R.random(); u=R.choice(ppl+["info","sales","purchase"]) ; em=f"{u}@{dom}" if dom and r<.5 else (f"{R.choice(ppl)}@{R.choice(['gmail.com','yahoo.com','rediffmail.com'])}" if r<.7 else (name.lower().replace(' ','')[:R.randint(6,14)]+R.choice(['','.in','india','123'])+"@gmail.com" if r<.76 else None))
            f=R.choice(phones) if R.random()<.55 else None
            if agent and s=="WEB_RFQ": f,em=agent
            q=R.choice(pins) if h is p else R.choice(h[2].split()); q=q if R.random()>.05 else q[:3]+R.choice("0123456789")+q[4:]
            rid=f"S{len(recs):05d}"; recs.append(dict(record_id=rid,source=s,name=nm(old if old and R.random()<.4 else name),gstin=g,email=em,phone=f,city=R.choice([h[0],h[0],*V.get(h[0],[])]),state_code=h[1],pin=q if R.random()<.85 else None,website=None)); lab[rid]=e
    while len(recs)<n:
        a=R.choice(A)+(" "+R.choice(A) if R.random()<.25 else ""); b=R.choice(B); p=R.choice(PL); nme=f"{a} {b}"; d=f"{a.lower().replace(' ','')}{R.choice(['','tech','india',str(k)])}{k}.{R.choice(['in','com','co.in'])}" if R.random()<.7 else None
        c=R.choices(["plain","notax","branches","same_name","sisters","renamed","agent","new"],[42,14,8,12,8,4,8,4])[0]
        if c=="branches": comp(nme,p,c,dom=d,br=R.sample([x for x in PL if x!=p],R.randint(1,2)))
        elif c=="notax": comp(nme,p,c,tax=False,dom=d)
        elif c=="same_name": comp(nme,p,c,dom=d); comp(nme,p,c,dom=d and "x"+d if R.random()<.7 else None,tax=R.random()<.8)
        elif c=="sisters": [comp(f"{a} {w}",p,c,dom=d) for w in R.sample(B,2)]
        elif c=="renamed": comp(nme,p,c,dom=d,old=f"{R.choice(A)} {R.choice(B)}")
        elif c=="agent": comp(nme,p,c,dom=d,agent=R.choice(ag))
        elif c=="new": comp(nme,p,c,dom=d); comp("New "+nme,p,c,dom=None)
        else: comp(nme,p,c,dom=d)
    R.shuffle(recs); return recs,lab,case
