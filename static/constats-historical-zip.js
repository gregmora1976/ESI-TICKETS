/* Standard ZIP reader, used locally in the browser; exported for Node tests. */
(function(root){
  'use strict';
  const MAX_PDF=80*1024*1024,MAX_ENTRIES=2000;
  const crcTable=Uint32Array.from({length:256},(_,i)=>{for(let n=0;n<8;n++)i=(i&1)?(0xedb88320^(i>>>1)):(i>>>1);return i>>>0;});
  function crc32(chunks){let crc=0xffffffff;for(const chunk of chunks)for(const byte of chunk)crc=crcTable[(crc^byte)&255]^(crc>>>8);return (crc^0xffffffff)>>>0;}
  async function bytes(blob){return new Uint8Array(await blob.arrayBuffer());}
  async function readZip(file){
    const tailOffset=Math.max(0,file.size-65557),tail=await bytes(file.slice(tailOffset));
    const dv=new DataView(tail.buffer);let end=-1;
    for(let i=tail.length-22;i>=0;i--){
      if(dv.getUint32(i,true)===0x06054b50 && i+22+dv.getUint16(i+20,true)===tail.length){end=i;break;}
    }
    if(end<0)throw Error('ZIP illisible.');
    const n=dv.getUint16(end+10,true),size=dv.getUint32(end+12,true),offset=dv.getUint32(end+16,true);
    if(dv.getUint16(end+4,true)||dv.getUint16(end+6,true)||dv.getUint16(end+8,true)!==n||n===65535||n>MAX_ENTRIES||size>16*1024*1024||offset+size>tailOffset+end)throw Error('ZIP64, multipartie ou archive trop grande : scindez le ZIP.');
    const data=await bytes(file.slice(offset,offset+size)),v=new DataView(data.buffer);let p=0;const items=[];
    for(let i=0;i<n;i++){
      if(p+46>data.length||v.getUint32(p,true)!==0x02014b50)throw Error('Répertoire ZIP invalide.');
      const crc=v.getUint32(p+16,true),flag=v.getUint16(p+8,true),method=v.getUint16(p+10,true),compressed=v.getUint32(p+20,true),uncompressed=v.getUint32(p+24,true),nl=v.getUint16(p+28,true),extra=v.getUint16(p+30,true),comment=v.getUint16(p+32,true),local=v.getUint32(p+42,true);
      if(p+46+nl+extra+comment>data.length)throw Error('Entrée ZIP tronquée.');
      const name=new TextDecoder(flag&0x800?'utf-8':'windows-1252').decode(data.slice(p+46,p+46+nl));
      p+=46+nl+extra+comment;
      if(!/\.pdf$/i.test(name)||name.startsWith('__MACOSX/'))continue;
      const label=file.name+' / '+name;
      if(flag&1||![0,8].includes(method)||uncompressed>MAX_PDF||!uncompressed||compressed>MAX_PDF+1024*1024||local+30>offset){
        items.push({name:label,state:'error',message:'Entrée chiffrée, trop volumineuse ou compression non prise en charge.'});continue;
      }
      items.push({name:label,state:'waiting',async get(){
        const h=await bytes(file.slice(local,local+30)),hd=new DataView(h.buffer);
        if(h.length!==30||hd.getUint32(0,true)!==0x04034b50||hd.getUint16(8,true)!==method||hd.getUint16(6,true)&1)throw Error('En-tête ZIP invalide.');
        const start=local+30+hd.getUint16(26,true)+hd.getUint16(28,true);
        if(start+compressed>offset)throw Error('Données ZIP hors limites.');
        const part=file.slice(start,start+compressed);
        if(method===0){if(part.size!==uncompressed)throw Error('Taille ZIP incorrecte.');const content=await bytes(part);if(crc32([content])!==crc)throw Error('Contrôle CRC ZIP incorrect.');return new File([content],name.split('/').pop(),{type:'application/pdf'});}
        if(typeof DecompressionStream==='undefined')throw Error('Ce navigateur ne prend pas en charge les ZIP. Décompressez l’archive sur votre ordinateur.');
        const reader=part.stream().pipeThrough(new DecompressionStream('deflate-raw')).getReader();let total=0,chunks=[];
        try{for(;;){let {done,value}=await reader.read();if(done)break;total+=value.length;if(total>uncompressed||total>MAX_PDF)throw Error('Taille ZIP décompressée excessive.');chunks.push(value);}}finally{await reader.cancel().catch(()=>{});}
        if(total!==uncompressed)throw Error('PDF compressé incomplet.');
        if(crc32(chunks)!==crc)throw Error('Contrôle CRC ZIP incorrect.');
        return new File(chunks,name.split('/').pop(),{type:'application/pdf'});
      }});
    }
    return items;
  }
  if(typeof module==='object'&&module.exports)module.exports={readZip,crc32};
  else root.ESIHistoricalZip={readZip};
})(typeof globalThis!=='undefined'?globalThis:this);
