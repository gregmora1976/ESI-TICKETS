const {test}=require('node:test');
const assert=require('node:assert/strict');
const {deflateRawSync}=require('node:zlib');
const {readZip,crc32}=require('./static/constats-historical-zip.js');
const {File}=require('node:buffer');
globalThis.File=File;
function zip(name,content,method=8,corrupt=false){
 const file=Buffer.from(content),encoded=method===8?deflateRawSync(file):file,nb=Buffer.from(name),crc=crc32([file]);
 const local=Buffer.alloc(30);local.writeUInt32LE(0x04034b50);local.writeUInt16LE(20,4);local.writeUInt16LE(method,8);local.writeUInt32LE(crc,14);local.writeUInt32LE(encoded.length,18);local.writeUInt32LE(file.length,22);local.writeUInt16LE(nb.length,26);
 const central=Buffer.alloc(46);central.writeUInt32LE(0x02014b50);central.writeUInt16LE(20,4);central.writeUInt16LE(20,6);central.writeUInt16LE(method,10);central.writeUInt32LE(corrupt?crc+1:crc,16);central.writeUInt32LE(encoded.length,20);central.writeUInt32LE(file.length,24);central.writeUInt16LE(nb.length,28);
 const end=Buffer.alloc(22);end.writeUInt32LE(0x06054b50);end.writeUInt16LE(1,8);end.writeUInt16LE(1,10);end.writeUInt32LE(46+nb.length,12);end.writeUInt32LE(30+nb.length+encoded.length,16);
 return new File([local,nb,encoded,central,nb,end],'old.zip');
}
test('ZIP stored and deflate, nested PDF',async()=>{
 for(const method of [0,8]){
  const list=await readZip(zip('dossier/test.pdf','%PDF-1.7 data',method));
  assert.equal(list.length,1);const f=await list[0].get();assert.equal(f.name,'test.pdf');assert.equal(await f.text(),'%PDF-1.7 data');
 }
});
test('ignore non-PDF',async()=>assert.equal((await readZip(zip('x.txt','abc'))).length,0));
test('CRC mismatch is rejected',async()=>{
 const items=await readZip(zip('x.pdf','%PDF-test',0,true));await assert.rejects(items[0].get(),/CRC/);
});
test('invalid ZIP is rejected',async()=>assert.rejects(readZip(new File(['junk'],'bad.zip')),/illisible/));
