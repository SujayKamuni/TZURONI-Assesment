async function pageFunction(context) {
    const results=[];
    const pause=()=>new Promise(resolve=>setTimeout(resolve,650));
    const fetchDoc=async url=>{
        const response=await fetch(url,{credentials:'omit',redirect:'error',signal:AbortSignal.timeout(7500)});
        if(!response.ok) throw Error('unavailable');
        return new DOMParser().parseFromString(await response.text(),'text/html');
    };
    const value=txt=>{
        const m=(txt||'').replace(/,/g,'').trim().match(/^(\d+(?:\.\d+)?)\s*([KMB萬万]?)$/i);
        return m?Math.round(Number(m[1])*({'':1,K:1000,M:1e6,B:1e9,'萬':10000,'万':10000}[m[2].toUpperCase()])):null;
    };
    const count=(txt,re)=>value(txt?.match(re)?.[1]);
    if(context.request.userData.metricPost) {
        const postId=context.request.userData.metricPost;
        if(location.hostname!=='www.moomoo.com'||!/^\/(?:hant\/|hans\/)?(?:community\/)?(?:profile|user)\//.test(location.pathname))
            return {postId,error:'unavailable'};
        await new Promise(resolve=>setTimeout(resolve,3500));
        const lines=document.body.innerText.split('\n').map(x=>x.trim()).filter(Boolean);
        const stats=lines.slice(0,100).join(' ').match(/(?:^|\s)([\d,.]+[KMB萬万]?)\s*(?:Followers\b|粉絲|粉丝)(?:$|\s)/i);
        return {postId,authorFollowers:value(stats?.[1]),followerDisplay:stats?.[1],type:'profile',hasCount:!!stats};
    }
    for(const {url,userData} of context.request.userData.posts){
        const {postId}=userData;
        const link=new URL(url);
        if(location.hostname!=='www.moomoo.com'||link.origin!==location.origin||!link.pathname.endsWith(postId)) continue;
        const row={postId};
        try {
            const doc=await fetchDoc(url);
            const data=JSON.parse(doc.querySelector('script[type="application/ld+json"]')?.textContent||'{}');
            const stats=doc.querySelector('meta[property="og:description"]')?.content||'';
            row.reposts=count(stats,/([\d,.]+[KMB萬万]?)\s*(?:reposts?|轉發|转发)\b/i);
            row.views=count(stats,/([\d,.]+[KMB萬万]?)\s*(?:views?|瀏覽|浏览)/i);
            row.likes=count(stats,/([\d,.]+[KMB萬万]?)\s*(?:likes?|讚|赞)/i);
            const profile=new URL(data.author?.url||'/',location.origin);
            row.publicProfile=profile.origin===location.origin && /^\/(?:hant\/|hans\/)?(?:community\/)?(?:profile|user)\//.test(profile.pathname);
            if(row.publicProfile){
                await pause();
                const page=await fetchDoc(profile.href);
                const desc=page.querySelector('meta[property="og:description"]')?.content||'';
                const sections=[...page.querySelectorAll('[class*="fans"],[class*="follow"],[class*="user-info"]')];
                const candidates=sections.map(x=>x.textContent.trim()).filter(s=>s.length<260);
                const found=[desc,...candidates].map(s=>s.match(/([\d,.]+[KMB萬万]?)\s*(?:followers?\b|粉絲|粉丝)/i)?.[1]).find(Boolean);
                row.authorFollowers=value(found);
                row.followerDisplay=found;
                if(!found && context.customData.renderProfiles){
                    await context.enqueueRequest({url:profile.href,uniqueKey:'profile-'+postId,userData:{metricPost:postId}});
                }
            }
        }catch{row.error='incomplete';}
        results.push(row);
        await pause();
    }
    return results;
}
