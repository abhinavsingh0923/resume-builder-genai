import os
import requests
import base64
import shutil
import streamlit as st
from langchain_core.documents import Document
from langchain_core.prompts import ChatPromptTemplate
from langchain_text_splitters import Language, RecursiveCharacterTextSplitter
from langchain_chroma import Chroma
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_huggingface import HuggingFaceEmbeddings
from langchain_core.messages import SystemMessage, HumanMessage
from langchain_community.document_loaders import GitLoader
from langchain_core.prompts import PromptTemplate
from langchain_core.runnables import RunnablePassthrough
from langchain_core.output_parsers import StrOutputParser
from core.config import GEMINI_MODEL_NAME

# --- CONFIGURATION ---
GITHUB_API_BASE = "https://api.github.com"
HEADERS = {
    "Accept": "application/vnd.github.v3+json"
}

# Key files that define project dependencies
DEPENDENCY_FILES = {
    'requirements.txt', 'Pipfile', 'pyproject.toml', 'setup.py', # Python
    'package.json', # Node/JS
    'go.mod', # Go
    'pom.xml', 'build.gradle', # Java
    'Cargo.toml', # Rust
    'Gemfile', # Ruby
    'composer.json' # PHP
}

DEVOPS_FILES = {
    'Dockerfile', 'Containerfile', 'docker-compose.yml', 'docker-compose.yaml',
    'Procfile', 'fly.toml', 'vercel.json', 'netlify.toml',
    'Makefile'
}

def get_user_repos(username):
    """
    Fetches all public repository names for a given GitHub user.
    """
    repos_list = []
    page = 1
    url = f"{GITHUB_API_BASE}/users/{username}/repos"
    
    print(f"Fetching repositories for user: {username}...")

    while True:
        params = {
            "page": page,
            "per_page": 100,
            "sort": "updated" # Sort by updated to get most relevant recent work
        }
        
        try:
            response = requests.get(url, params=params, headers=HEADERS)
            if response.status_code != 200:
                print(f"Error fetching repos: {response.status_code}")
                break
                
            data = response.json()
            if not data:
                break

            for repo in data:
                repos_list.append({
                    "name": repo['name'],
                    "full_name": repo['full_name'],
                    "html_url": repo['html_url'],
                    "default_branch": repo['default_branch'],
                    "updated_at": repo['updated_at']
                })
            
            page += 1
        except Exception as e:
            print(f"Exception fetching repos: {e}")
            break

    return repos_list

def get_repo_file_structure(owner, repo):
    """Fetches the file tree of the repository."""
    url = f"{GITHUB_API_BASE}/repos/{owner}/{repo}/git/trees/main?recursive=1"
    response = requests.get(url, headers=HEADERS)
    
    if response.status_code == 404:
        # Try master if main fails
        url = f"{GITHUB_API_BASE}/repos/{owner}/{repo}/git/trees/master?recursive=1"
        response = requests.get(url, headers=HEADERS)

    if response.status_code != 200:
        return []
    
    return response.json().get("tree", [])

def get_file_content(url):
    """Fetches and decodes raw content from GitHub."""
    response = requests.get(url, headers=HEADERS)
    if response.status_code == 200:
        content = response.json()
        if "content" in content and content["encoding"] == "base64":
            try:
                return base64.b64decode(content["content"]).decode('utf-8')
            except UnicodeDecodeError:
                return "" 
    return ""

def analyze_repo_dependencies(owner, repo_name):
    """
    Analyzes a repo's dependency files to determine its tech stack and nature.
    Returns a summary string or dict.
    """
    print(f"Analyzing dependencies for {owner}/{repo_name}...")
    file_tree = get_repo_file_structure(owner, repo_name)
    documents = []
    
    # Filter for dependency files
    for item in file_tree:
        path = item['path']
        filename = path.split('/')[-1]
        
        is_dependency = filename in DEPENDENCY_FILES
        is_devops = filename in DEVOPS_FILES
        
        if item['type'] == 'blob' and (is_dependency or is_devops):
            if "lock" in filename: continue
            
            content = get_file_content(item['url'])
            if content:
                doc_type = "dependency_file" if is_dependency else "devops_config"
                doc = Document(page_content=content, metadata={"source": path, "type": doc_type})
                documents.append(doc)

    if not documents:
        return {"tech_stack": "Unknown", "summary": "No dependency files found."}

    # Split documents
    text_splitter = RecursiveCharacterTextSplitter(chunk_size=2000, chunk_overlap=200)
    texts = text_splitter.split_documents(documents)

    # Simple analysis using Gemini directly (skipping Chroma/RAG for this step for speed/simplicity if possible, 
    # but using the reference approach of direct LLM context if it fits, else RAG)
    
    # The reference used RAG for this, but for dependency files which are usually small text, we can probably 
    # just stuff them into the prompt if they aren't huge. 
    # However, to be safe and consistent with reference:
    
    # We will just concatenate the first N dependency files content to avoid token limits without RAG overhead if possible,
    # or just use the LLM directly on the text.
    context_text = "\n\n".join([f"--- {d.metadata['source']} ---\n{d.page_content[:3000]}" for d in documents[:5]]) 

    llm = ChatGoogleGenerativeAI(model=GEMINI_MODEL_NAME, temperature=0.1)
    
    prompt = f"""
    You are a Technical Analyst. Analyze these dependency files to determine the project type and tech stack.
    
    Files:
    {context_text}
    
    Return a valid JSON object with:
    - "tech_stack": list of key languages/frameworks
    - "project_type": e.g. "Web App", "Data Science", "API", "Library"
    - "relevance_keywords": list of keywords describing the project (e.g. "React", "Docker", "AWS", "Machine Learning")
    """
    
    try:
        response = llm.invoke(prompt)
        # Simple parsing - in a real app better JSON parsing is needed
        # We'll just return the raw text if parsing fails, or try to return a dict
        import json
        clean_content = response.content.replace("```json", "").replace("```", "").strip()
        analysis = json.loads(clean_content)
        return analysis
    except Exception as e:
        print(f"Error analyzing dependencies: {e}")
        return {"tech_stack": [], "project_type": "Unknown", "relevance_keywords": []}

def filter_repos_by_jd(repos, username, job_description):
    """
    Filters the list of user repos to find those matching the JD.
    """
    relevant_repos = []
    
    # First, get a quick analysis of the JD requirements
    llm = ChatGoogleGenerativeAI(model=GEMINI_MODEL_NAME, temperature=0.1)
    jd_analysis_prompt = f"""
    Extract the key technical requirements and project types from this Job Description:
    {job_description}
    
    Return a comma-separated list of keywords (e.g., "Python, Django, AWS, Kubernetes").
    """
    jd_keywords = llm.invoke(jd_analysis_prompt).content
    print(f"JD Keywords: {jd_keywords}")
    
    # We can check the top 5-10 most recent repos to save time
    # In a full production app, this would be a background job
    repos_to_check = repos[:6] 
    
    for repo in repos_to_check:
        owner = username
        name = repo['name']
        
        analysis = analyze_repo_dependencies(owner, name)
        
        # Check matching
        # We can ask LLM if this project is relevant to the JD
        match_prompt = f"""
        Job Description Keywords: {jd_keywords}
        
        Project Analysis:
        Type: {analysis.get('project_type')}
        Stack: {analysis.get('tech_stack')}
        Keywords: {analysis.get('relevance_keywords')}
        
        Is this project relevant to the job description? Return "YES" or "NO".
        """
        match_res = llm.invoke(match_prompt).content.strip().upper()
        
        if "YES" in match_res:
            relevant_repos.append({
                "repo": repo,
                "analysis": analysis
            })
            
    return relevant_repos

def generate_project_description(repo_url, branch, job_description):
    """
    Clones repo, processes it, and generates resume bullet points.
    """
    repo_name = repo_url.rstrip("/").split("/")[-1].replace(".git", "")
    temp_dir = f"./temp_repo_data/{repo_name}"
    
    # Cleanup previous run
    if os.path.exists(temp_dir):
        shutil.rmtree(temp_dir)
        
    try:
        print(f"Cloning {repo_url}...")
        loader = GitLoader(
            clone_url=repo_url,
            repo_path=temp_dir,
            branch=branch,
            file_filter=lambda file_path: file_path.endswith((".py", ".js", ".ts", ".md", ".java", ".go", ".dockerfile", "Dockerfile", ".yaml"))
        )
        docs = loader.load()
        
        if not docs:
            return "Could not load documents."
            
        text_splitter = RecursiveCharacterTextSplitter(chunk_size=1500, chunk_overlap=200)
        splits = text_splitter.split_documents(docs)
        
        embeddings = HuggingFaceEmbeddings(model_name="all-MiniLM-L6-v2")
        
        # Use Chroma instead of FAISS
        # utilizing a temporary collection name to avoid conflicts if possible, 
        # or just let it be ephemeral if configured that way.
        vectorstore = Chroma.from_documents(
            documents=splits, 
            embedding=embeddings,
            collection_name=f"repo_{repo_name}_{branch}"
        )
        
        retriever = vectorstore.as_retriever(search_type="similarity", search_kwargs={"k": 8})
        llm = ChatGoogleGenerativeAI(model=GEMINI_MODEL_NAME, temperature=0.7)
        
        template = """
        You are an expert technical resume writer.
        I have a GitHub repository containing my code. 
        Your goal is to write exactly 3 bullet points based on the provided Job Description (JD) and my Code Context.
        
        STRICT STRUCTURE RULES:
        1. **Bullet 1 (The "Builder" Point):** Focus ONLY on the main functionality/architecture of the project found in the code. What does this code actually do?
        2. **Bullet 2 & 3 (The "Hired" Points):** Focus on the Job Description requirements. Look for evidence in the code (libraries, patterns, or tools) that matches the JD keywords.
        
        Formatting Rules:
        - Start each bullet with a strong Action Verb.
        - Keep each bullet under 25 words.
        - Use "Action + Tool + Result" format.
        - Add a "Technologies Used" line at the very bottom.

        Job Description:
        {job_description}

        Context (My Code Snippets):
        {context}
        """
        
        prompt = PromptTemplate.from_template(template)
        rag_chain = (
            {"context": retriever, "job_description": RunnablePassthrough()}
            | prompt
            | llm
            | StrOutputParser()
        )
        
        response = rag_chain.invoke(job_description)
        
        # Clean up Chroma collection if possible or just let it go (it's local file or memory)
        # For simplicity in this script, we just return the response.
        try:
             vectorstore.delete_collection()
        except:
             pass
             
        return response
        
    except Exception as e:
        return f"Error generating description: {e}"
        
    finally:
        if os.path.exists(temp_dir):
            try:
                shutil.rmtree(temp_dir)
            except:
                pass

def scan_and_generate_projects(username, job_description, update_status_func=None):
    """
    Orchestrates the entire flow:
    1. Fetch all repos
    2. Filter by JD relevance
    3. Generate descriptions for top matches
    4. Extract skills
    
    Returns: Tuple (projects_list, extracted_skills_list)
    """
    # Helper to safeguard progress updates
    def notify(msg, progress):
        if update_status_func:
            try:
                update_status_func(msg, progress)
            except:
                pass # Fail gracefully if callback signature doesn't match
                
    notify("Fetching repositories...", 0.1)
    repos = get_user_repos(username)
    
    if not repos:
        notify("No repositories found.", 1.0)
        return [], []
        
    notify(f"Found {len(repos)} repositories. Analyzing relevance...", 0.2)
    
    # Filter (This includes dependency analysis)
    relevant_repos = filter_repos_by_jd(repos, username, job_description)
    
    final_projects = []
    all_extracted_skills = set()
    
    total_relevant = len(relevant_repos)
    if total_relevant == 0:
        notify("No relevant projects found matching the JD.", 1.0)
        return [], []
        
    for i, item in enumerate(relevant_repos):
        repo_data = item['repo']
        repo_name = repo_data['name']
        html_url = repo_data['html_url']
        default_branch = repo_data['default_branch']
        
        # Calculate progress: starts at 0.3, goes up to 0.9 based on project count
        current_progress = 0.3 + (i / total_relevant) * 0.6
        notify(f"Generating description for {repo_name}...", current_progress)
        
        result = generate_project_description(html_url, default_branch, job_description)
        
        description = result.get("description", "No description generated.")
        skills = result.get("skills", [])
        
        # Add extracted skills
        for s in skills: 
            all_extracted_skills.add(s)
        
        project_entry = f"**{repo_name}** ({html_url})\n{description}"
        final_projects.append(project_entry)
        
    notify("Finalizing...", 1.0)
    return final_projects, list(all_extracted_skills)


