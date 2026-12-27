async function pageFunction(context) {
    // Public channel previews only. Ignore link cards, embedded media and forwarded text.
    const {channel,code,term}=context.request.userData;
    if(location.hostname!=='t.me' || location.pathname.toLowerCase()!=='/s/'+channel.toLowerCase())
        return {error:'not-public-preview',code};
    const parseCount = value => {
        const m=(value||'').trim().replace(/,/g,'').match(/^(\d+(?:\.\d+)?)\s*([KMB]?)$/i);
        if(!m) return null;
        return Math.round(Number(m[1])*({'':1,K:1000,M:1000000,B:1000000000}[m[2].toUpperCase()]));
    };
    const audience=[...document.querySelectorAll('.tgme_channel_info_counter')]
        .find(x=>/subscribers/i.test(x.querySelector('.counter_type')?.textContent||''));
    const subscribers=audience?.querySelector('.counter_value')?.textContent;
    const results=[];
    for(const item of document.querySelectorAll('.tgme_widget_message[data-post]')){
        const postId=item.dataset.post;
        if(!postId.toLowerCase().startsWith(channel.toLowerCase()+'/') || !/\/\d+$/.test(postId)) continue;
        const writtenAt=item.querySelector('.tgme_widget_message_date time')?.dateTime;
        const text=item.querySelector('.tgme_widget_message_text')?.innerText?.trim();
        if(!writtenAt || !text || Date.parse(writtenAt)<Date.parse(context.customData.since)
              || !text.toLowerCase().includes(term.toLowerCase())) continue;
        const thumb=[...item.querySelectorAll('.tgme_reaction')].find(x=>x.querySelector('b')?.textContent==='👍');
        const views=item.querySelector('.tgme_widget_message_views')?.textContent;
        results.push({stockCode:code,postId,channel,writtenAt,url:'https://t.me/'+postId,text,
            views:parseCount(views),likes:parseCount(thumb?.lastChild?.textContent),
            channelSubscribers:parseCount(subscribers),viewsDisplay:views,subscribersDisplay:subscribers,
            forwarded:!!item.querySelector('.tgme_widget_message_forwarded_from')});
    }
    return results.length?results:[{type:'notice',code,channel}];
}
