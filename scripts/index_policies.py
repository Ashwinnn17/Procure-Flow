"""Create a dedicated index and upsert synthetic policy passages; never delete an index."""
import asyncio
import os
from app.store import POLICIES
from app.retrieval import es_client, embedding

async def main():
    index=os.getenv('ELASTICSEARCH_INDEX','procureflow-policies-v1')
    model=os.getenv('EMBEDDING_MODEL','sentence-transformers/all-MiniLM-L6-v2')
    vectors=[embedding(p['title']+' '+p['text']) for p in POLICIES]
    async with es_client() as client:
        exists=await client.head('/'+index)
        if exists.status_code==404:
            response=await client.put('/'+index,json={'mappings':{'_meta':{'embedding_model':model},'properties':{
                'id':{'type':'keyword'},'title':{'type':'text'},'text':{'type':'text'},'tags':{'type':'keyword'},
                'embedding':{'type':'dense_vector','dims':len(vectors[0]),'index':True,'similarity':'cosine'}}}})
            response.raise_for_status()
        else:
            exists.raise_for_status()
            mapping=await client.get('/'+index+'/_mapping');mapping.raise_for_status()
            if mapping.json()[index]['mappings'].get('_meta',{}).get('embedding_model')!=model:
                raise RuntimeError('Existing index uses another model. Set a new ELASTICSEARCH_INDEX; this script never deletes data.')
        for policy,vector in zip(POLICIES,vectors):
            result=await client.put('/'+index+'/_doc/'+policy['id'],json=dict(**policy,embedding=vector))
            result.raise_for_status()
        response=await client.post('/'+index+'/_refresh');response.raise_for_status()
    print(f'Indexed {len(POLICIES)} synthetic policy passages in {index}.')

if __name__=='__main__': asyncio.run(main())
