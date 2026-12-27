async function pageFunction(context) {
    await new Promise(resolve=>setTimeout(resolve,2400));
    const items = [];
    for(const node of document.querySelectorAll('[data-post-id]')){
        const body=node.querySelector('[data-ast-root]');
        if(!body) continue;
        const display=node.querySelector('small span[title*="年"]')?.title;
        const m=display?.match(/(\d{4})年(\d+)月(\d+)日 (\d+):(\d+):(\d+)/);
        if(!m) continue;
        const date=new Date(+m[1],Number(m[2])-1,+m[3],+m[4],+m[5],+m[6]);
        const id=node.dataset.postId;
        const likes=node.querySelector('label[for$="-like-like"]')?.innerText.trim();
        body.querySelectorAll('blockquote').forEach(n=>n.remove());
        const text=body.innerText.trim();
        items.push({postId:id,title:node.id==='1'?document.title.split(' | LIHKG')[0]:'',
            writtenAt:date.toISOString(),display,zone:Intl.DateTimeFormat().resolvedOptions().timeZone,
            text,likes:likes && /^\d+$/.test(likes)? Number(likes):null,url:location.href+'?post='+node.id});
    }
    return items.length ? items : [{error:'missing posts', url:location.href}];
}
