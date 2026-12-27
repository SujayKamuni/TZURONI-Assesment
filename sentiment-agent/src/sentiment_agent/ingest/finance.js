async function pageFunction(context) {
 const collected=new Map();
 for(let i=0;i<25;i++){
   await new Promise(resolve=>setTimeout(resolve,1350));
   const links = [...document.querySelectorAll('a[href*="/thread/"]')];
   for (const a of links){
     const id=a.href.match(/thread\/(\d+)/)?.[1];
     if (!id || collected.has(id)) continue;
     const parent=a.parentElement.parentElement;
     collected.set(id,{id,url:a.href,description:parent.innerText.slice(0,500),html:collected.size===0?parent.outerHTML.slice(0,2300):null});
   }
   if(!links.length) continue;
   links.at(-1).scrollIntoView({block:'start'});
 }
 return [...collected.values()];
}
