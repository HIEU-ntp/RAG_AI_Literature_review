#!/usr/bin/env python
import os
import sys
import uvicorn

# Set working directory to project root
project_root = os.path.dirname(os.path.abspath(__file__))
os.chdir(project_root)
sys.path.insert(0, project_root)

if __name__ == "__main__":
    uvicorn.run(
        "src.research_rag.api:app",
        host="0.0.0.0",
        port=8080,
        reload=False
    )
