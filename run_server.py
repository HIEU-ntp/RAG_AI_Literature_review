#!/usr/bin/env python
import os
import sys
import uvicorn

# Set working directory
os.chdir('/Users/dominhhieu/VinUni/Group121/A20-App-121')
sys.path.insert(0, '/Users/dominhhieu/VinUni/Group121/A20-App-121')

if __name__ == "__main__":
    uvicorn.run(
        "src.research_rag.api:app",
        host="0.0.0.0",
        port=8080,
        reload=False
    )
